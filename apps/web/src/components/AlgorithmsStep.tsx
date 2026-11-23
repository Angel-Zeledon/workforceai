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
  TaskType,
  ValidationSettings as ValidationSettingsValue,
} from '@/api/types';
import { AlgorithmCard } from './AlgorithmCard';
import { AlgorithmList } from './AlgorithmList';
import {
  entriesFromSelection,
  parseTrainError,
  selectionFromEntries,
} from './AlgorithmsStep.helpers';
import { ForecastSettings } from './ForecastSettings';
import { resolveForecast } from './ForecastSettings.helpers';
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

  const toggle = (id: string) =>
    update((d) => ({
      ...d,
      entries: d.entries.some((e) => e.id === id)
        ? d.entries.filter((e) => e.id !== id)
        : [...d.entries, { id, mode: 'auto', params: {} }],
    }));

  return (
    <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[280px_minmax(0,1fr)]">
      <AlgorithmList
        task={task}
        models={models}
        selectedIds={entries.map((e) => e.id)}
        onToggle={toggle}
        disabled={disabled}
      />
      <div className="min-w-0">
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
            disabled={disabled}
          />
        )}
        <p
          className="mb-2.5 mt-0.5 text-[12.5px] text-ink-500 dark:text-ink-400"
          aria-live="polite"
        >
          {t('algorithms.step.selected', { count: n })}
        </p>
        {entries.map((entry) => (
          <AlgorithmCard
            key={entry.id}
            task={task}
            entry={entry}
            name={nameOf(entry.id)}
            error={err && err.modelId === entry.id ? err : null}
            onChange={(next) =>
              update((d) => ({
                ...d,
                entries: d.entries.map((e) => (e.id === next.id ? next : e)),
              }))
            }
            onRemove={() =>
              update((d) => ({ ...d, entries: d.entries.filter((e) => e.id !== entry.id) }))
            }
            disabled={disabled}
          />
        ))}
        {err && !err.modelId && (
          <p role="alert" className="mb-2 text-sm text-danger-700 dark:text-danger-400">
            {err.message}
          </p>
        )}
      </div>
    </div>
  );
}
