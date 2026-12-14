/**
 * The models stage of the pipeline editor: pick one or several algorithms and
 * configure each (Automatic / Manual). Every change is handed up at once
 * (`onChange`), so nothing is lost when moving between stages; training
 * happens in the train stage. Time-series pipelines also set the forecast
 * horizon and cross-validation folds here; classification / regression
 * pipelines set their folds, fold strategy and an optional group column.
 */

import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type {
  ForecastSettings as ForecastSettingsValue,
  ModelCard,
  ModelSelection,
  ModelSelectionEntry,
  PipelineSpecStep,
  TaskType,
  ValidationSettings as ValidationSettingsValue,
} from '@/api/types';
import type { DatasetColumn } from '@/api/endpoints';
import { AlgorithmCard } from './AlgorithmCard';
import { AlgorithmRecipe } from './AlgorithmRecipe';
import { AlgorithmList } from './AlgorithmList';
import {
  entriesFromSelection,
  parseTrainError,
  recommendedIds,
  selectionFromEntries,
} from './AlgorithmsStep.helpers';
import { Button } from '@/components/ui/Button';
import { AutoMLSettings } from './automl/AutoMLSettings';
import { AlgorithmBreadthOptions } from './AlgorithmsStep.breadth';
import { ForecastSettings } from './ForecastSettings';
import { resolveForecast } from './ForecastSettings.helpers';
import {
  entryKey,
  freeRecipes,
  baseAlreadyScales,
  recipeKey,
  recipesAvailable,
  variantsOf,
} from './recipes.helpers';
import { ValidationSettings } from './ValidationSettings';
import { hasValidationSettings } from './ValidationSettings.helpers';

export interface AlgorithmsStepProps {
  task: TaskType;
  models: ModelCard[];
  modelSelection: ModelSelection;
  /** The selection after every change. */
  onChange: (selection: ModelSelection) => void;
  disabled?: boolean;
  /** Error from the last save / execute attempt (422s are placed on the card). */
  trainError?: unknown;
  /** Rows in the pipeline's dataset, when known (time series: length check). */
  datasetRows?: number | null;
  /** Time series: columns the user may pick as the date column. */
  dateColumns?: string[];
  /** Time series: the columns that look like dates. */
  dateCandidates?: string[];
  /** Classification / regression: columns that may hold the CV groups. */
  groupColumns?: string[];
  /** The dataset's columns and the pipeline's steps: tell when Automatic would not need to scale. */
  datasetColumns?: DatasetColumn[];
  steps?: PipelineSpecStep[];
  target?: string | null;
  /** Workspace whose AutoML caps are shown. */
  workspaceId?: string | null;
}

interface Draft {
  entries: ModelSelectionEntry[];
  forecast: ForecastSettingsValue;
  /** Only stored once the user touches it, so untouched pipelines keep the
   *  engine defaults. */
  validation: ValidationSettingsValue | undefined;
}

export function AlgorithmsStep({
  task,
  models,
  modelSelection,
  onChange,
  disabled,
  trainError,
  datasetRows,
  dateColumns,
  dateCandidates,
  groupColumns,
  datasetColumns,
  steps,
  target,
  workspaceId,
}: AlgorithmsStepProps) {
  const { t } = useTranslation('experiments');
  const isForecast = task === 'time_series';
  const hasValidation = hasValidationSettings(task);
  // Local, so settings an entry does not use right now (Manual values while in
  // Automatic) survive switching back.
  const [draft, setDraft] = useState<Draft>(() => ({
    entries: entriesFromSelection(modelSelection),
    forecast: resolveForecast(modelSelection.forecast),
    validation: modelSelection.validation,
  }));
  const latest = useRef(draft);

  function update(change: (d: Draft) => Draft) {
    const next = change(latest.current);
    latest.current = next;
    setDraft(next);
    onChange(
      selectionFromEntries(
        modelSelection,
        next.entries,
        isForecast ? next.forecast : undefined,
        hasValidation ? next.validation : undefined,
      ),
    );
  }

  const { entries, forecast, validation } = draft;
  const nameOf = (id: string) => models.find((m) => m.id === id)?.name ?? id;
  const n = entries.length;
  const err = parseTrainError(trainError);

  const hasRecipes = recipesAvailable(task);
  const baseScales = hasRecipes && baseAlreadyScales(datasetColumns, target ?? null, steps);
  const variants = variantsOf(modelSelection);

  // New algorithms start with Automatic; saved ones keep what they had.
  const toggle = (id: string) =>
    update((d) => {
      if (d.entries.some((e) => e.id === id)) {
        return { ...d, entries: d.entries.filter((e) => e.id !== id) };
      }
      const fresh: ModelSelectionEntry = hasRecipes
        ? { id, recipe: { mode: 'auto' }, mode: 'auto', params: {} }
        : { id, mode: 'auto', params: {} };
      return { ...d, entries: [...d.entries, fresh] };
    });

  const recommended = recommendedIds(task, models);
  const missingRecommended = recommended.filter((id) => !entries.some((e) => e.id === id));
  const addRecommended = () =>
    update((d) => ({
      ...d,
      entries: [
        ...d.entries,
        ...recommended
          .filter((id) => !d.entries.some((e) => e.id === id))
          .map((id): ModelSelectionEntry =>
            hasRecipes
              ? { id, recipe: { mode: 'auto' }, mode: 'auto', params: {} }
              : { id, mode: 'auto', params: {} },
          ),
      ],
    }));

  return (
    <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[280px_minmax(0,1fr)]">
      {recommended.length > 0 && (
        <div
          data-testid="recommended-algorithms"
          className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-[12px] border border-accent-200 bg-accent-50/60 px-3.5 py-2.5 text-[13px] dark:border-accent-900 dark:bg-accent-950/30 lg:col-span-2"
        >
          <span className="min-w-0 text-ink-800 dark:text-ink-100">
            <span className="font-semibold">{t('algorithms.recommended.title')}</span>{' '}
            <span className="text-ink-600 dark:text-ink-300">
              <span data-i18n-ignore>{recommended.map(nameOf).join(', ')}</span>. {t('algorithms.recommended.why')}
            </span>
          </span>
          <Button variant="primary" disabled={disabled || missingRecommended.length === 0} onClick={addRecommended}>
            {missingRecommended.length === 0
              ? t('algorithms.recommended.done')
              : t('algorithms.recommended.use')}
          </Button>
        </div>
      )}
      <AlgorithmList
        task={task}
        models={models}
        selectedIds={entries.map((e) => e.id)}
        onToggle={toggle}
        disabled={disabled}
      />
      <div className="min-w-0">
        {task !== 'clustering' && task !== 'anomaly' && (
          <AutoMLSettings
            task={task}
            selection={modelSelection}
            onChange={onChange}
            workspaceId={workspaceId}
            disabled={disabled}
          />
        )}
        <AlgorithmBreadthOptions
          task={task}
          workspaceId={workspaceId}
          selection={modelSelection}
          onChange={onChange}
          disabled={disabled}
        />
        {isForecast && (
          <ForecastSettings
            value={forecast}
            onChange={(next) => update((d) => ({ ...d, forecast: next }))}
            rows={datasetRows}
            dateColumns={dateColumns}
            dateCandidates={dateCandidates}
            disabled={disabled}
          />
        )}
        {hasValidation && (
          <ValidationSettings
            task={task}
            value={validation}
            onChange={(next) => update((d) => ({ ...d, validation: next }))}
            groupColumns={groupColumns}
            dateCandidates={dateCandidates}
            dateColumns={dateColumns}
            disabled={disabled}
          />
        )}
        <p
          className="mb-2.5 mt-0.5 text-[12.5px] text-ink-500 dark:text-ink-400"
          aria-live="polite"
        >
          {t('algorithms.step.selected', { count: n })}
        </p>
        {entries.map((entry) => {
          const key = entryKey(entry);
          const traits = models.find((m) => m.id === entry.id)?.traits;
          const sameModel = entries.filter((e) => e.id === entry.id);
          const recipeName = (e: ModelSelectionEntry) => {
            const r = e.recipe;
            if (!r || r.mode === 'base') return t('algorithms.recipe.base');
            if (r.mode === 'auto') return t('algorithms.recipe.auto');
            return variants.find((v) => v.id === r.variant_id)?.name ?? t('algorithms.recipe.missing');
          };
          // Two cards of one algorithm are told apart by their recipe.
          const name =
            hasRecipes && sameModel.length > 1
              ? `${nameOf(entry.id)} (${recipeName(entry)})`
              : nameOf(entry.id);
          return (
            <AlgorithmCard
              key={key}
              task={task}
              entry={entry}
              name={name}
              error={err && err.modelId === entry.id ? err : null}
              onChange={(next) =>
                update((d) => ({
                  ...d,
                  entries: d.entries.map((e) => (entryKey(e) === key ? next : e)),
                }))
              }
              onRemove={() =>
                update((d) => ({ ...d, entries: d.entries.filter((e) => entryKey(e) !== key) }))
              }
              disabled={disabled}
              recipe={
                hasRecipes ? (
                  <AlgorithmRecipe
                    entry={entry}
                    name={name}
                    traits={traits}
                    baseScales={baseScales}
                    variants={variants}
                    taken={sameModel.filter((e) => e !== entry).map((e) => recipeKey(e.recipe))}
                    free={freeRecipes(entries, entry.id, variants)}
                    disabled={disabled}
                    onChange={(recipe) =>
                      update((d) => ({
                        ...d,
                        entries: d.entries.map((e) => (entryKey(e) === key ? { ...e, recipe } : e)),
                      }))
                    }
                    onAddAgain={() =>
                      update((d) => {
                        const next = freeRecipes(d.entries, entry.id, variants)[0];
                        if (!next) return d;
                        const at = d.entries.findIndex((e) => entryKey(e) === key);
                        const copy: ModelSelectionEntry = {
                          id: entry.id,
                          recipe: next,
                          mode: 'auto',
                          params: {},
                        };
                        return {
                          ...d,
                          entries: [...d.entries.slice(0, at + 1), copy, ...d.entries.slice(at + 1)],
                        };
                      })
                    }
                  />
                ) : undefined
              }
            />
          );
        })}
        {err && !err.modelId && (
          <p role="alert" className="mb-2 text-sm text-danger-700 dark:text-danger-400">
            {err.message}
          </p>
        )}
      </div>
    </div>
  );
}
