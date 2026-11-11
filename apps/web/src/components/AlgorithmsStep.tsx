/**
 * Step 3 of the Pipeline Studio: pick one or several algorithms and
 * configure each (Automatic / Manual) before training. Edits are held in
 * a local draft; "Cancel" discards it, "Train N algorithms" hands the
 * resulting `model_selection` to the page (`onTrain`).
 */

import { Play } from 'lucide-react';
import { useState } from 'react';
import type { ModelCard, ModelSelection, ModelSelectionEntry, TaskType } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { AlgorithmCard } from './AlgorithmCard';
import { AlgorithmList } from './AlgorithmList';
import {
  entriesFromSelection,
  parseTrainError,
  selectionFromEntries,
} from './AlgorithmsStep.helpers';
import { Stepper } from './Stepper';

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
}: AlgorithmsStepProps) {
  const [entries, setEntries] = useState<ModelSelectionEntry[]>(() =>
    entriesFromSelection(modelSelection),
  );
  const nameOf = (id: string) => models.find((m) => m.id === id)?.name ?? id;
  const n = entries.length;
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
          <p className="mb-2.5 mt-0.5 text-[12.5px] text-ink-500" aria-live="polite">
            {n} {n === 1 ? 'algorithm' : 'algorithms'} selected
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
          <div className="sticky bottom-0 flex justify-end gap-2 bg-[#f7f7f8] py-2 dark:bg-ink-950">
            <Button variant="secondary" onClick={onCancel} disabled={training}>
              Cancel
            </Button>
            <Button
              variant="primary"
              icon={Play}
              disabled={n === 0 || training}
              onClick={() => onTrain(selectionFromEntries(modelSelection, entries))}
            >
              {training ? 'Starting...' : `Train ${n} ${n === 1 ? 'algorithm' : 'algorithms'}`}
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}
