/**
 * Step 3 of the Pipeline Studio: pick one or several algorithms and
 * configure each (Automatic / Manual) before training. Edits are held in
 * a local draft; "Cancel" discards it, "Train N algorithms" hands the
 * resulting `model_selection` to the page (`onTrain`). Time-series
 * pipelines also set the forecast horizon and cross-validation folds here;
 * classification / regression pipelines set their folds, fold strategy and
 * an optional group column.
 */

import { Play } from 'lucide-react';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type {
  ForecastSettings as ForecastSettingsValue,
  ModelCard,
  ModelSelection,
  ModelSelectionEntry,
  TaskType,
  ValidationSettings as ValidationSettingsValue,
} from '@/api/types';
import { Button } from '@/components/ui/Button';
import { AlgorithmCard } from './AlgorithmCard';
import { AlgorithmList } from './AlgorithmList';
import {
  entriesFromSelection,
  parseTrainError,
  selectionFromEntries,
} from './AlgorithmsStep.helpers';
import { ForecastSettings } from './ForecastSettings';
import { minRowsForForecast, resolveForecast } from './ForecastSettings.helpers';
import { Stepper } from './Stepper';
import { ValidationSettings } from './ValidationSettings';
import {
  hasValidationSettings,
  resolveValidation,
  validationProblem,
} from './ValidationSettings.helpers';

export interface AlgorithmsStepProps {
  task: TaskType;
  models: ModelCard[];
  modelSelection: ModelSelection;
  /** Persist the selection, save the spec and start a run. */
  onTrain: (selection: ModelSelection) => void;
  onCancel: () => void;
  training?: boolean;
  /** Error from the last save / execute attempt (422s are placed on the card). */
  trainError?: unknown;
  /** Results page of the latest run, when one exists. */
  resultsHref?: string | null;
  /** Rows in the pipeline's dataset, when known (time series: length check). */
  datasetRows?: number | null;
  /** Time series: columns the user may pick as the date column. */
  dateColumns?: string[];
  /** Time series: the columns that look like dates. */
  dateCandidates?: string[];
  /** Classification / regression: columns that may hold the CV groups. */
  groupColumns?: string[];
}

export function AlgorithmsStep({
  task,
  models,
  modelSelection,
  onTrain,
  onCancel,
  training,
  trainError,
  resultsHref,
  datasetRows,
  dateColumns,
  dateCandidates,
  groupColumns,
}: AlgorithmsStepProps) {
  const { t } = useTranslation('experiments');
  const [entries, setEntries] = useState<ModelSelectionEntry[]>(() =>
    entriesFromSelection(modelSelection),
  );
  const isForecast = task === 'time_series';
  const [forecast, setForecast] = useState<ForecastSettingsValue>(() =>
    resolveForecast(modelSelection.forecast),
  );
  const hasValidation = hasValidationSettings(task);
  // Only stored once the user touches it, so untouched pipelines keep the
  // engine defaults and their stored selection unchanged.
  const [validation, setValidation] = useState<ValidationSettingsValue | undefined>(
    () => modelSelection.validation,
  );
  const validationBlocked =
    hasValidation && validationProblem(resolveValidation(validation, task)) !== null;
  const seriesTooShort =
    isForecast && datasetRows != null && datasetRows < minRowsForForecast(resolveForecast(forecast));
  const nameOf = (id: string) => models.find((m) => m.id === id)?.name ?? id;
  const n = entries.length;
  // Why Train is off, said in words (a `title` never reaches touch or keyboard users).
  const trainBlocker =
    n === 0
      ? t('algorithms.step.reasonNone')
      : seriesTooShort
        ? t('algorithms.step.reasonSeries')
        : validationBlocked
          ? t('algorithms.step.reasonValidation')
          : null;
  const err = parseTrainError(trainError);

  const toggle = (id: string) =>
    setEntries((prev) =>
      prev.some((e) => e.id === id)
        ? prev.filter((e) => e.id !== id)
        : [...prev, { id, mode: 'auto', params: {} }],
    );

  return (
    <div className="space-y-4">
      <Stepper current="algorithms" resultsHref={resultsHref} />
      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[280px_1fr]">
        <div className="lg:max-h-[calc(100vh-13rem)] lg:overflow-y-auto">
          <AlgorithmList
            task={task}
            models={models}
            selectedIds={entries.map((e) => e.id)}
            onToggle={toggle}
            disabled={training}
          />
        </div>
        <div className="lg:max-h-[calc(100vh-13rem)] lg:overflow-y-auto lg:pr-1">
          {isForecast && (
            <ForecastSettings
              value={forecast}
              onChange={setForecast}
              rows={datasetRows}
              dateColumns={dateColumns}
              dateCandidates={dateCandidates}
              disabled={training}
            />
          )}
          {hasValidation && (
            <ValidationSettings
              task={task}
              value={validation}
              onChange={setValidation}
              groupColumns={groupColumns}
              disabled={training}
            />
          )}
          <p className="mb-2.5 mt-0.5 text-[12.5px] text-ink-500 dark:text-ink-400" aria-live="polite">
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
                setEntries((prev) => prev.map((e) => (e.id === next.id ? next : e)))
              }
              onRemove={() => setEntries((prev) => prev.filter((e) => e.id !== entry.id))}
            />
          ))}
          {err && !err.modelId && (
            <p role="alert" className="mb-2 text-sm text-danger-600 dark:text-danger-500">
              {err.message}
            </p>
          )}
          <div className="sticky bottom-0 flex flex-wrap items-center justify-end gap-2 bg-canvas py-2 dark:bg-ink-950">
            {trainBlocker && !training && (
              <p
                id="algorithms-train-blocker"
                className="mr-auto text-[12.5px] text-ink-500 dark:text-ink-400"
              >
                {trainBlocker}
              </p>
            )}
            <Button variant="secondary" onClick={onCancel} disabled={training}>
              {t('actions.cancel', { ns: 'common' })}
            </Button>
            <Button
              variant="primary"
              icon={Play}
              disabled={n === 0 || training || seriesTooShort || validationBlocked}
              aria-describedby={trainBlocker && !training ? 'algorithms-train-blocker' : undefined}
              onClick={() =>
                onTrain(
                  selectionFromEntries(
                    modelSelection,
                    entries,
                    isForecast ? forecast : undefined,
                    hasValidation ? validation : undefined,
                  ),
                )
              }
            >
              {training ? t('algorithms.step.starting') : t('algorithms.step.train', { count: n })}
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}
