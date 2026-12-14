/**
 * Experiment configuration form — schema-aware but opinionated.
 *
 * Replaced the generic form + "Run plan" duo on /new-experiment with
 * a curated, visual layout. Maintainer (Moez, 2026-05-15) feedback:
 *
 *   - "Run plan" was redundant: experiments always compare models. The
 *     submit always sends plan='compare'.
 *   - Redundant noise dropped entirely (`preprocess`, `log_experiment`,
 *     `verbose`, `n_jobs`) — UI app doesn't need them.
 *   - `train_size` is a modern slider, not a number input.
 *   - Preprocessing toggles get visual cards with mini SVG aids so a user
 *     can decide without re-reading documentation.
 *   - CV / reproducibility / compute live in a quieter bottom row.
 *
 * Schema source of truth is still `describe/setup-params(task)` — we read
 * defaults + descriptions from there, but render dedicated widgets for the
 * params we care about instead of the generic input-per-kind fallback.
 */

import { AdvancedSection } from '@/components/ui/AdvancedSection';
import { useId } from 'react';
import { useTranslation } from 'react-i18next';
import type { CvFoldStrategy, SetupParam, SetupParamSchema } from '@/api/types';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { Select } from '@/components/ui/Select';
import { formatInteger, formatPercent } from '@/i18n/format';
import { setupParamKey, useHyperparamLocalizer } from '@/i18n/hyperparams';
import type { ParamValues } from './DynamicForm.helpers';
import { resolveValidation, withGroupColumn } from './ValidationSettings.helpers';
import { HelpTip, WithHelp, type HelpId } from '@/components/ui/HelpTip';

export interface ExperimentConfigFormProps {
  schema: SetupParamSchema;
  values: ParamValues;
  onChange: (next: ParamValues) => void;
  disabled?: boolean;
  /** Optional row count from the picked DataSource — used to show the
   *  absolute train / test row split next to the slider. */
  rowCount?: number;
  /** Columns that may hold the CV groups (every column but the target). */
  columns?: string[];
}

const HIDDEN_PARAM_NAMES = new Set([
  'target',
  'train_size',     // rendered as the slider below
  'preprocess',     // always true
  'log_experiment', // UI doesn't expose mlflow toggling
  'verbose',        // UI doesn't expose stdout logging
  'n_jobs',         // always -1 (use all cores)
]);

// We hand-render these. Everything else falls through to a small "Other
// options" group at the bottom so future engine params don't silently
// disappear from the UI.
const HAND_RENDERED = new Set([
  ...HIDDEN_PARAM_NAMES,
  'normalize',
  'transformation',
  'remove_outliers',
  'feature_selection',
  'fold',
  'fold_strategy',
  'fold_groups',
  'session_id',
  'use_gpu',
]);

export function ExperimentConfigForm({
  schema,
  values,
  onChange,
  disabled,
  rowCount,
  columns,
}: ExperimentConfigFormProps) {
  const { t } = useTranslation('experiments');
  // The engine's descriptions are English; show them in the interface language
  // (English, or a parameter the catalogue lacks, keeps the server text).
  const localize = useHyperparamLocalizer();
  const params = schema.parameters.map((p) => localize(p, setupParamKey(p.name)));
  const byName = new Map(params.map((p) => [p.name, p]));

  function setOne(name: string, v: unknown) {
    onChange({ ...values, [name]: v });
  }

  function valueOr<T>(name: string, fallback: T): T {
    const v = values[name];
    if (v === undefined || v === null) return fallback;
    return v as T;
  }

  const trainSize = Math.round(valueOr('train_size', 0.7) * 100);
  const others = params.filter(
    (p) => !HAND_RENDERED.has(p.name),
  );

  return (
    <div className="space-y-6">
      {/* ── Train/test split ─────────────────────────────────────── */}
      <SubSection
        help="terms.train_test_split"
        title={t('configForm.split.title')}
        hint={byName.get('train_size')?.description}
      >
        <TrainSizeSlider
          value={trainSize}
          onChange={(pct) => setOne('train_size', pct / 100)}
          disabled={disabled}
          rowCount={rowCount}
        />
      </SubSection>

      {/* ── Preprocessing cards ──────────────────────────────────── */}
      <SubSection
        help="studio.preprocessing"
        title={t('configForm.preprocessing.title')}
        hint={t('configForm.preprocessing.hint')}
      >
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
          <PreprocCard
            label={t('configForm.preprocessing.normalize')}
            help="studio.cfgNormalize"
            description={t('configForm.preprocessing.normalizeBody')}
            checked={valueOr('normalize', false)}
            onToggle={(b) => setOne('normalize', b)}
            disabled={disabled}
            visual={<NormalizeVisual on={valueOr('normalize', false)} />}
          />
          <PreprocCard
            label={t('configForm.preprocessing.transformation')}
            help="studio.cfgTransformation"
            description={t('configForm.preprocessing.transformationBody')}
            checked={valueOr('transformation', false)}
            onToggle={(b) => setOne('transformation', b)}
            disabled={disabled}
            visual={<TransformationVisual on={valueOr('transformation', false)} />}
          />
          <PreprocCard
            label={t('configForm.preprocessing.removeOutliers')}
            help="studio.cfgRemoveOutliers"
            description={t('configForm.preprocessing.removeOutliersBody')}
            checked={valueOr('remove_outliers', false)}
            onToggle={(b) => setOne('remove_outliers', b)}
            disabled={disabled}
            visual={<OutlierVisual on={valueOr('remove_outliers', false)} />}
          />
          <PreprocCard
            label={t('configForm.preprocessing.featureSelection')}
            help="studio.cfgFeatureSelection"
            description={t('configForm.preprocessing.featureSelectionBody')}
            checked={valueOr('feature_selection', false)}
            onToggle={(b) => setOne('feature_selection', b)}
            disabled={disabled}
            visual={<FeatureSelVisual on={valueOr('feature_selection', false)} />}
          />
        </div>
      </SubSection>

      <AdvancedSection formId="experiment-config" hint={t('configForm.advancedHint')}>
        {/* ── CV / reproducibility / compute ──────────────────────── */}
        <SubSection
          help="terms.cross_validation"
          title={t('configForm.cv.title')}
          hint={t('configForm.cv.hint')}
        >
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <Field label={t('configForm.cv.folds')} help="terms.cross_validation" hint={byName.get('fold')?.description}>
              {() => (
                <FoldStepper
                  value={valueOr('fold', 10)}
                  onChange={(n) => setOne('fold', n)}
                  min={byName.get('fold')?.minimum ?? 2}
                  max={Math.min(byName.get('fold')?.maximum ?? 20, 20)}
                  disabled={disabled}
                />
              )}
            </Field>

            <Field label={t('configForm.cv.foldStrategy')} help="terms.fold_strategy" hint={byName.get('fold_strategy')?.description}>
              {() => (
                <Segmented
                  options={(byName.get('fold_strategy')?.choices ?? []).map((c) => ({
                    value: c,
                    label: c in FOLD_STRATEGY_KEY
                      ? t(FOLD_STRATEGY_KEY[c as keyof typeof FOLD_STRATEGY_KEY])
                      : c,
                  }))}
                  value={valueOr('fold_strategy', 'stratifiedkfold')}
                  onChange={(v) => setOne('fold_strategy', v)}
                  disabled={disabled}
                />
              )}
            </Field>

            {byName.has('fold_groups') && (
              <Field label={t('configForm.cv.groupColumn')} help="terms.group_folds">
                {(labelId) => (
                  <GroupColumnPicker
                    labelId={labelId}
                    columns={columns}
                    value={(values.fold_groups as string | null | undefined) ?? ''}
                    disabled={disabled}
                    onChange={(column) => {
                      // Keep fold_strategy consistent with the group column
                      // (same rule as the Studio's cross-validation card).
                      const next = withGroupColumn(
                        resolveValidation(
                          {
                            fold_strategy: valueOr<CvFoldStrategy | undefined>(
                              'fold_strategy',
                              undefined,
                            ),
                          },
                          schema.task,
                        ),
                        column,
                        schema.task,
                      );
                      onChange({
                        ...values,
                        fold_strategy: next.fold_strategy,
                        fold_groups: next.fold_groups ?? null,
                      });
                    }}
                  />
                )}
              </Field>
            )}

            <Field label={t('configForm.cv.seed')} help="terms.random_seed" hint={byName.get('session_id')?.description}>
              {(labelId) => (
                <SeedInput
                  labelId={labelId}
                  value={(values.session_id as number | null | undefined) ?? null}
                  onChange={(v) => setOne('session_id', v)}
                  disabled={disabled}
                />
              )}
            </Field>

            <Field label={t('configForm.cv.useGpu')} help="studio.useGpu" hint={byName.get('use_gpu')?.description}>
              {(labelId) => (
                <ToggleRow
                  labelId={labelId}
                  checked={valueOr('use_gpu', false)}
                  onChange={(b) => setOne('use_gpu', b)}
                  disabled={disabled}
                  labelOn={t('configForm.cv.gpuOn')}
                  labelOff={t('configForm.cv.gpuOff')}
                />
              )}
            </Field>
          </div>
        </SubSection>

        {/* ── Future-proofing: any engine params we don't hand-render ── */}
        {others.length > 0 && (
          <SubSection
            title={t('configForm.others.title')}
            hint={t('configForm.others.hint')}
          >
            <div className="space-y-2">
              {others.map((p) => (
                <GenericFallback
                  key={p.name}
                  param={p}
                  value={values[p.name] ?? p.default}
                  onChange={(v) => setOne(p.name, v)}
                  disabled={disabled}
                />
              ))}
            </div>
          </SubSection>
        )}
      </AdvancedSection>
    </div>
  );
}

// ────────────────────────────────────────────────── primitives

function SubSection({
  title,
  hint,
  help,
  children,
}: {
  title: string;
  hint?: string;
  help?: HelpId;
  children: React.ReactNode;
}) {
  return (
    <section>
      <header className="mb-2">
        <h3 className="text-sm font-semibold text-ink-900 dark:text-ink-50">
          {help ? <WithHelp id={help}>{title}</WithHelp> : title}
        </h3>
        {hint && <p className="text-xs text-ink-500 dark:text-ink-400 mt-0.5">{hint}</p>}
      </header>
      {children}
    </section>
  );
}

function Field({
  label,
  hint,
  help,
  children,
}: {
  label: string;
  hint?: string;
  help?: HelpId;
  /** Receives the label's id so the control(s) can point `aria-labelledby` at it. */
  children: (labelId: string) => React.ReactNode;
}) {
  const labelId = useId();
  return (
    <div className="rounded-lg border border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 p-3">
      <span className="inline-flex items-center gap-1">
        <span id={labelId} className="text-xs font-medium text-ink-700 dark:text-ink-300">
          {label}
        </span>
        {help && <HelpTip id={help} />}
      </span>
      <div role="group" aria-labelledby={labelId} className="mt-2">
        {children(labelId)}
      </div>
      {hint && <p className="text-[11px] text-ink-500 dark:text-ink-400 mt-2">{hint}</p>}
    </div>
  );
}

// ────────────────────────────────────────────────── Train-size slider

function TrainSizeSlider({
  value,
  onChange,
  disabled,
  rowCount,
}: {
  value: number;
  onChange: (pct: number) => void;
  disabled?: boolean;
  rowCount?: number;
}) {
  const { t } = useTranslation('experiments');
  const trainRows = rowCount ? Math.round((rowCount * value) / 100) : null;
  const testRows = rowCount ? rowCount - (trainRows ?? 0) : null;
  const presets = [60, 70, 75, 80, 85];

  return (
    <div className="rounded-lg border border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 p-4 space-y-3">
      {/* Big visual bar */}
      <div className="relative h-10 rounded-md overflow-hidden border border-ink-200 dark:border-ink-800">
        <div
          className="absolute inset-y-0 left-0 bg-accent-500/85 transition-[width] duration-150 ease-out"
          style={{ width: `${value}%` }}
        />
        <div
          className="absolute inset-y-0 right-0 bg-ink-300 dark:bg-ink-700 transition-[width] duration-150 ease-out"
          style={{ width: `${100 - value}%` }}
        />
        <div className="absolute inset-0 flex items-center justify-between px-3 text-xs font-semibold text-white">
          <span style={{ opacity: value > 18 ? 1 : 0 }}>
            {t('configForm.split.train', { pct: formatPercent(value / 100, 0) })}
            {trainRows != null && (
              <span className="ml-1 opacity-80 font-normal">
                {t('configForm.split.trainRows', { count: trainRows, rows: formatInteger(trainRows) })}
              </span>
            )}
          </span>
          <span
            className="text-ink-900 dark:text-ink-50"
            style={{ opacity: 100 - value > 12 ? 1 : 0 }}
          >
            {testRows != null && (
              <span className="mr-1 opacity-70 font-normal">
                {t('configForm.split.testRows', { count: testRows, rows: formatInteger(testRows) })}
              </span>
            )}
            {t('configForm.split.test', { pct: formatPercent((100 - value) / 100, 0) })}
          </span>
        </div>
      </div>

      {/* Native slider — 1% steps, 50-95 range */}
      <input
        type="range"
        min={50}
        max={95}
        step={1}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        disabled={disabled}
        aria-label={t('configForm.split.sliderAria')}
        aria-valuetext={t('configForm.split.sliderValue', {
          train: formatPercent(value / 100, 0),
          test: formatPercent((100 - value) / 100, 0),
        })}
        className="w-full accent-accent-500"
      />

      {/* Preset chips */}
      <div className="flex items-center gap-1.5">
        {presets.map((p) => (
          <button
            key={p}
            type="button"
            onClick={() => onChange(p)}
            disabled={disabled}
            aria-pressed={value === p}
            className={`text-xs px-2.5 py-1 rounded-full transition-colors ${
              value === p
                ? 'bg-ink-900 dark:bg-ink-50 text-white dark:text-ink-900'
                : 'bg-ink-100 dark:bg-ink-800 text-ink-700 dark:text-ink-300 hover:bg-ink-200 dark:hover:bg-ink-700'
            }`}
          >
            {p}/{100 - p}
          </button>
        ))}
      </div>
    </div>
  );
}

// ────────────────────────────────────────────────── Preprocessing card

function PreprocCard({
  label,
  help,
  description,
  checked,
  onToggle,
  disabled,
  visual,
}: {
  label: string;
  help: HelpId;
  description: string;
  checked: boolean;
  onToggle: (b: boolean) => void;
  disabled?: boolean;
  visual: React.ReactNode;
}) {
  return (
    <div className="relative">
    <button
      type="button"
      onClick={() => !disabled && onToggle(!checked)}
      disabled={disabled}
      aria-pressed={checked}
      className={`text-left rounded-lg border p-3 transition-all ${
        checked
          ? 'border-accent-500 bg-accent-500/5 dark:bg-accent-500/10 shadow-soft-1'
          : 'border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 hover:border-ink-300 dark:hover:border-ink-700'
      } disabled:opacity-50 disabled:cursor-not-allowed`}
    >
      <div className="flex items-start justify-between gap-2 mb-2">
        <span className="text-sm font-semibold text-ink-900 dark:text-ink-50">
          {label}
        </span>
        <SwitchVisual checked={checked} disabled={disabled} />
      </div>
      <div className="h-16 rounded bg-ink-50 dark:bg-ink-950/40 px-2 py-1 flex items-center justify-center">
        {visual}
      </div>
      <p className="text-[11px] text-ink-500 dark:text-ink-400 mt-2 pr-6 leading-snug">{description}</p>
    </button>
    <span className="absolute bottom-2 right-2">
      <HelpTip id={help} />
    </span>
    </div>
  );
}

/** Focusable on/off switch. Needs a name via `aria-label` or `aria-labelledby`. */
function Switch({
  checked,
  onChange,
  disabled,
  ...aria
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  disabled?: boolean;
  'aria-label'?: string;
  'aria-labelledby'?: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      disabled={disabled}
      {...aria}
      onClick={(e) => {
        e.stopPropagation();
        if (!disabled) onChange(!checked);
      }}
      className="shrink-0 rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 focus-visible:ring-offset-1 disabled:cursor-not-allowed"
    >
      <SwitchVisual checked={checked} disabled={disabled} />
    </button>
  );
}

/** The switch track and thumb only; decorative (the parent control carries the state). */
function SwitchVisual({ checked, disabled }: { checked: boolean; disabled?: boolean }) {
  return (
    <span
      aria-hidden="true"
      className={`relative inline-flex h-5 w-9 items-center rounded-full transition-colors shrink-0 cursor-pointer ${
        checked ? 'bg-accent-500' : 'bg-ink-300 dark:bg-ink-700'
      } ${disabled ? 'opacity-50 cursor-not-allowed' : ''}`}
    >
      <span
        className={`inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform ${
          checked ? 'translate-x-4' : 'translate-x-0.5'
        }`}
      />
    </span>
  );
}

// ────────────────────────────────────────────────── Preprocessing visuals

function NormalizeVisual({ on }: { on: boolean }) {
  // Off: skewed; On: centered bell. Pure SVG so it scales crisp.
  const offBars = [4, 9, 16, 26, 38, 30, 22, 16, 10, 6];
  const onBars = [3, 8, 18, 32, 44, 44, 32, 18, 8, 3];
  const bars = on ? onBars : offBars;
  return (
    <svg width="100%" height="100%" viewBox="0 0 100 40" preserveAspectRatio="none">
      {bars.map((h, i) => (
        <rect
          key={i}
          x={i * 10 + 1}
          y={40 - h}
          width={8}
          height={h}
          rx={1}
          className={on ? 'fill-accent-500' : 'fill-ink-400 dark:fill-ink-600'}
        />
      ))}
    </svg>
  );
}

function TransformationVisual({ on }: { on: boolean }) {
  // Off: heavy right-skewed curve; On: symmetric bell.
  const pts = on
    ? 'M0,38 C20,38 30,8 50,8 C70,8 80,38 100,38'
    : 'M0,38 C5,38 8,8 18,8 C40,8 60,38 100,38';
  return (
    <svg width="100%" height="100%" viewBox="0 0 100 40" preserveAspectRatio="none">
      <path
        d={pts}
        fill="none"
        strokeWidth={2}
        strokeLinecap="round"
        className={on ? 'stroke-accent-500' : 'stroke-ink-400 dark:stroke-ink-600'}
      />
    </svg>
  );
}

function OutlierVisual({ on }: { on: boolean }) {
  // Cluster + a few stragglers; when on, stragglers fade.
  const cluster = [
    [30, 22],
    [38, 28],
    [42, 20],
    [48, 26],
    [55, 22],
    [60, 28],
    [50, 30],
    [44, 18],
  ];
  const outliers = [
    [12, 8],
    [88, 34],
    [90, 6],
  ];
  return (
    <svg width="100%" height="100%" viewBox="0 0 100 40">
      {cluster.map(([x, y], i) => (
        <circle
          key={i}
          cx={x}
          cy={y}
          r={2.2}
          className="fill-accent-500"
        />
      ))}
      {outliers.map(([x, y], i) => (
        <circle
          key={`o${i}`}
          cx={x}
          cy={y}
          r={2.2}
          className={
            on
              ? 'fill-rose-500/20 stroke-rose-500/40 stroke-1'
              : 'fill-rose-500'
          }
          strokeDasharray={on ? '1.5,1.5' : undefined}
        />
      ))}
    </svg>
  );
}

function FeatureSelVisual({ on }: { on: boolean }) {
  // Sorted feature importance bars; when on, low bars fade.
  const heights = [34, 28, 22, 18, 14, 10, 7, 5, 4, 3];
  return (
    <svg width="100%" height="100%" viewBox="0 0 100 40" preserveAspectRatio="none">
      {heights.map((h, i) => {
        const dim = on && i >= 6;
        return (
          <rect
            key={i}
            x={i * 10 + 2}
            y={40 - h}
            width={7}
            height={h}
            rx={1}
            className={
              dim
                ? 'fill-ink-300 dark:fill-ink-700'
                : on
                  ? 'fill-accent-500'
                  : 'fill-ink-400 dark:fill-ink-600'
            }
          />
        );
      })}
    </svg>
  );
}

// ────────────────────────────────────────────────── CV widgets

function FoldStepper({
  value,
  onChange,
  min,
  max,
  disabled,
}: {
  value: number;
  onChange: (n: number) => void;
  min: number;
  max: number;
  disabled?: boolean;
}) {
  const { t } = useTranslation('experiments');
  const dec = () => onChange(Math.max(min, value - 1));
  const inc = () => onChange(Math.min(max, value + 1));
  return (
    <div className="inline-flex items-center rounded-md border border-ink-200 dark:border-ink-800 overflow-hidden">
      <button
        type="button"
        onClick={dec}
        disabled={disabled || value <= min}
        aria-label={t('configForm.cv.foldsDecreaseAria')}
        className="px-3 py-1.5 text-sm hover:bg-ink-100 dark:hover:bg-ink-800 disabled:opacity-30"
      >
        −
      </button>
      <span aria-live="polite" className="px-3 py-1.5 text-sm font-semibold tabular-nums min-w-[2.5rem] text-center border-x border-ink-200 dark:border-ink-800">
        {value}
      </span>
      <button
        type="button"
        onClick={inc}
        disabled={disabled || value >= max}
        aria-label={t('configForm.cv.foldsIncreaseAria')}
        className="px-3 py-1.5 text-sm hover:bg-ink-100 dark:hover:bg-ink-800 disabled:opacity-30"
      >
        +
      </button>
    </div>
  );
}

function Segmented<T extends string>({
  options,
  value,
  onChange,
  disabled,
}: {
  options: Array<{ value: T; label: string }>;
  value: T;
  onChange: (v: T) => void;
  disabled?: boolean;
}) {
  return (
    <div className="inline-flex rounded-md bg-ink-100 dark:bg-ink-800 p-0.5">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          onClick={() => onChange(o.value)}
          disabled={disabled}
          aria-pressed={value === o.value}
          className={`text-xs px-2.5 py-1 rounded transition-colors ${
            value === o.value
              ? 'bg-white dark:bg-ink-900 text-ink-900 dark:text-ink-50 shadow-soft-1'
              : 'text-ink-600 dark:text-ink-400 hover:text-ink-900 dark:hover:text-ink-50'
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** Friendly labels for the engine's fold strategies; unknown ones show as-is. */
const FOLD_STRATEGY_KEY = {
  kfold: 'configForm.cv.strategies.kfold',
  stratifiedkfold: 'configForm.cv.strategies.stratifiedkfold',
  groupkfold: 'configForm.cv.strategies.groupkfold',
  stratifiedgroupkfold: 'configForm.cv.strategies.stratifiedgroupkfold',
  time_holdout: 'configForm.cv.strategies.time_holdout',
} as const;

/** Group column for group-aware CV: a select over the dataset's columns when
 *  they are known, else a free-text column name. */
function GroupColumnPicker({
  labelId,
  columns,
  value,
  onChange,
  disabled,
}: {
  labelId: string;
  columns?: string[];
  value: string;
  onChange: (column: string) => void;
  disabled?: boolean;
}) {
  const { t } = useTranslation('experiments');
  const options = columns && value && !columns.includes(value) ? [value, ...columns] : columns;
  return (
    <div className="flex items-center gap-1.5">
      {options ? (
        <Select
          aria-labelledby={labelId}
          className="w-full max-w-[16rem]"
          value={value}
          disabled={disabled}
          onChange={onChange}
          options={[
            { value: '', label: t('validation.noGroups') },
            ...options.map((c) => ({ value: c, label: c })),
          ]}
        />
      ) : (
        <input
          type="text"
          value={value}
          onChange={(e) => onChange(e.target.value.trim())}
          placeholder={t('configForm.cv.groupColumnPlaceholder')}
          aria-labelledby={labelId}
          disabled={disabled}
          className="input text-sm w-full max-w-[16rem]"
        />
      )}
      <InfoTooltip label={t('validation.groupColumnAboutAria')}>
        {t('validation.groupColumnAbout')}
      </InfoTooltip>
    </div>
  );
}

function SeedInput({
  labelId,
  value,
  onChange,
  disabled,
}: {
  labelId: string;
  value: number | null;
  onChange: (v: number | null) => void;
  disabled?: boolean;
}) {
  const { t } = useTranslation('experiments');
  return (
    <div className="flex items-center gap-2">
      <input
        type="number"
        value={value ?? ''}
        onChange={(e) => {
          const v = e.target.value.trim();
          onChange(v === '' ? null : Number(v));
        }}
        placeholder={t('configForm.cv.seedPlaceholder')}
        aria-labelledby={labelId}
        disabled={disabled}
        className="input text-sm w-32"
      />
      {value != null && (
        <button
          type="button"
          onClick={() => onChange(null)}
          disabled={disabled}
          className="text-xs text-ink-500 dark:text-ink-400 hover:text-ink-900 dark:hover:text-ink-50"
        >
          {t('configForm.cv.clear')}
        </button>
      )}
    </div>
  );
}

function ToggleRow({
  labelId,
  checked,
  onChange,
  disabled,
  labelOn,
  labelOff,
}: {
  labelId: string;
  checked: boolean;
  onChange: (b: boolean) => void;
  disabled?: boolean;
  labelOn: string;
  labelOff: string;
}) {
  return (
    <div className="flex items-center gap-2">
      <Switch checked={checked} onChange={onChange} disabled={disabled} aria-labelledby={labelId} />
      <span className="text-xs text-ink-700 dark:text-ink-300" aria-hidden="true">
        {checked ? labelOn : labelOff}
      </span>
    </div>
  );
}

// ────────────────────────────────────────────────── Generic fallback

function GenericFallback({
  param,
  value,
  onChange,
  disabled,
}: {
  param: SetupParam;
  value: unknown;
  onChange: (v: unknown) => void;
  disabled?: boolean;
}) {
  const { t } = useTranslation('experiments');
  // Known setup parameters have a translated label; a parameter a newer engine
  // adds shows its name made readable ("seasonal_period" -> "Seasonal period").
  const label = (t as unknown as (key: string, o: { defaultValue: string }) => string)(
    `configForm.paramLabels.${param.name}`,
    { defaultValue: param.name.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase()) },
  );
  // Minimal renderer — only types we expect to encounter for future engine
  // additions. Add a branch here for new parameter kinds.
  if (param.kind === 'bool') {
    return (
      <div className="flex items-center justify-between gap-3 px-3 py-2 rounded border border-ink-200 dark:border-ink-800">
        <div className="min-w-0">
          <p className="text-xs font-medium text-ink-900 dark:text-ink-50">
            {label}
          </p>
          {param.description && (
            <p className="text-[11px] text-ink-500 dark:text-ink-400">{param.description}</p>
          )}
        </div>
        <Switch
          checked={Boolean(value)}
          onChange={(b) => onChange(b)}
          disabled={disabled}
          aria-label={label}
        />
      </div>
    );
  }
  return (
    <div className="flex items-center justify-between gap-3 px-3 py-2 rounded border border-ink-200 dark:border-ink-800">
      <div className="min-w-0">
        <p className="text-xs font-medium text-ink-900 dark:text-ink-50">
          {label}
        </p>
        {param.description && (
          <p className="text-[11px] text-ink-500 dark:text-ink-400">{param.description}</p>
        )}
      </div>
      <input
        value={String(value ?? '')}
        onChange={(e) => onChange(e.target.value)}
        disabled={disabled}
        aria-label={label}
        className="input text-xs w-32"
      />
    </div>
  );
}
