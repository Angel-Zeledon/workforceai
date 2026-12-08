/** Turns a preflight fix into the edited pipeline it stands for. Pure. */
import type { PreflightFix } from '@/api/preflight';
import type {
  ForecastSettings,
  ModelSelection,
  ModelSelectionEntry,
  PipelineSpecStep,
  ValidationSettings,
} from '@/api/types';
import { entriesFromSelection, selectionFromEntries } from '@/components/AlgorithmsStep.helpers';
import { isGroupStrategy } from '@/components/ValidationSettings.helpers';
import type { StageKey } from '@/components/stageBar.helpers';

export interface FixContext {
  steps: PipelineSpecStep[];
  selection: ModelSelection;
  newStepId: () => string;
}

export interface FixResult {
  steps?: PipelineSpecStep[];
  selection?: ModelSelection;
  /** Stage to show. */
  go?: StageKey;
  /** Step to open in the editor. */
  openStep?: string;
  /** The same pipeline with another task, as a new pipeline. */
  switchTask?: string;
}

const str = (v: unknown) => (typeof v === 'string' ? v : '');
const num = (v: unknown) => (typeof v === 'number' ? v : undefined);

function withModels(
  sel: ModelSelection,
  change: (entries: ModelSelectionEntry[]) => ModelSelectionEntry[],
): ModelSelection {
  return selectionFromEntries(
    sel,
    change(entriesFromSelection(sel)),
    sel.forecast,
    sel.validation,
  );
}

const withValidation = (sel: ModelSelection, v: ValidationSettings): ModelSelection => ({
  ...sel,
  validation: { ...sel.validation, ...v },
});

const withForecast = (sel: ModelSelection, f: ForecastSettings): ModelSelection => ({
  ...sel,
  forecast: { ...sel.forecast, ...f },
});

function dropColumns(ctx: FixContext, columns: string[]): PipelineSpecStep[] {
  // A dropped column must not be left in another step.
  const cleaned = ctx.steps
    .map((s) =>
      s.type === 'drop_columns'
        ? s
        : { ...s, columns: s.columns.filter((c) => !columns.includes(c)) },
    )
    .filter((s, i) => s.columns.length > 0 || ctx.steps[i]!.columns.length === 0);
  const existing = cleaned.find((s) => s.type === 'drop_columns' && s.enabled);
  if (existing) {
    const merged = [...new Set([...existing.columns, ...columns])];
    return cleaned.map((s) => (s === existing ? { ...s, columns: merged } : s));
  }
  return [
    ...cleaned,
    { id: ctx.newStepId(), type: 'drop_columns', columns, params: {}, enabled: true },
  ];
}

/** What `fix` changes, or null for an action this build does not know. */
export function applyFix(fix: PreflightFix, ctx: FixContext): FixResult | null {
  const p = fix.params;
  const { selection } = ctx;
  const modelId = str(p.model_id);
  switch (fix.action) {
    case 'set_folds':
      return { selection: withValidation(selection, { fold: num(p.fold) }) };
    case 'drop_rare_classes':
      return { selection: withValidation(selection, { drop_rare_classes: true }) };
    case 'clear_groups': {
      const rest = { ...selection.validation };
      delete rest.fold_groups;
      if (isGroupStrategy(rest.fold_strategy)) delete rest.fold_strategy;
      return { selection: { ...selection, validation: rest } };
    }
    case 'set_horizon':
      return {
        selection: withForecast(selection, {
          fh: num(p.fh),
          ...(num(p.fold) !== undefined ? { fold: num(p.fold) } : {}),
        }),
      };
    case 'set_forecast_folds':
      return { selection: withForecast(selection, { fold: num(p.fold) }) };
    case 'set_date_column':
      return { selection: withForecast(selection, { date_column: str(p.column) }) };
    case 'clear_date_column': {
      const rest = { ...selection.forecast };
      delete rest.date_column;
      return { selection: { ...selection, forecast: rest } };
    }
    case 'set_duplicates':
      return {
        selection: withForecast(selection, {
          duplicates: p.rule === 'sum' ? 'sum' : p.rule === 'last' ? 'last' : 'mean',
        }),
      };
    case 'drop_bad_dates':
      return { selection: withForecast(selection, { bad_dates: 'drop' }) };
    case 'set_gap_fill':
      return {
        selection: withForecast(selection, {
          gap_fill: p.rule === 'interpolate' ? 'interpolate' : 'zero',
        }),
      };
    case 'set_series_column':
      return { selection: withForecast(selection, { series_column: str(p.column) }) };
    case 'clear_series_column': {
      const rest = { ...selection.forecast };
      delete rest.series_column;
      return { selection: { ...selection, forecast: rest } };
    }
    case 'clear_calendar': {
      const rest = { ...selection.forecast };
      delete rest.calendar;
      return { selection: { ...selection, forecast: rest } };
    }
    case 'add_model':
      return {
        selection: withModels(selection, (m) =>
          m.some((e) => e.id === modelId) ? m : [...m, { id: modelId, mode: 'auto', params: {} }],
        ),
      };
    case 'drop_text_targets':
      return {
        selection:
          p.scope === 'forecast'
            ? withForecast(selection, { drop_text_target: true })
            : withValidation(selection, { drop_text_target: true }),
      };
    case 'pick_target':
    case 'change_data':
      return { go: 'data' };
    case 'remove_model':
      return { selection: withModels(selection, (m) => m.filter((e) => e.id !== modelId)) };
    case 'reset_params':
      return {
        selection: withModels(selection, (m) =>
          m.map((e) => (e.id === modelId ? { ...e, mode: 'auto', params: {} } : e)),
        ),
      };
    case 'set_param':
      return {
        selection: withModels(selection, (m) =>
          m.map((e) =>
            e.id === modelId
              ? { ...e, mode: 'manual', params: { ...e.params, [str(p.param)]: p.value } }
              : e,
          ),
        ),
      };
    case 'drop_columns':
      return {
        steps: dropColumns(ctx, Array.isArray(p.columns) ? p.columns.map(String) : []),
      };
    case 'remove_step':
      return { steps: ctx.steps.filter((s) => s.id !== p.step_id) };
    case 'open_step':
      return { openStep: str(p.step_id) };
    case 'go_models':
      return { go: 'models' };
    case 'go_steps':
      return { go: 'columns' };
    case 'switch_task':
      return { switchTask: str(p.task) };
    default:
      return null;
  }
}

/** Fixes that only edit the pipeline are offered to people who can edit it. */
export const NAVIGATION_FIXES = new Set([
  'open_step',
  'go_models',
  'go_steps',
  'pick_target',
  'change_data',
]);
