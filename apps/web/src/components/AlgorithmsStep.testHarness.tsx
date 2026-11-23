/**
 * Test-only host of `AlgorithmsStep`: keeps the selection it hands up, as the
 * page does, with a Train button that applies the page's own rule
 * (`trainBlocker`) and reports what would be trained.
 */
import { useState, type ComponentProps } from 'react';
import type { ModelSelection } from '@/api/types';
import { AlgorithmsStep } from './AlgorithmsStep';
import { entriesFromSelection, selectionFromEntries, trainBlocker } from './AlgorithmsStep.helpers';

export type HarnessProps = Omit<ComponentProps<typeof AlgorithmsStep>, 'onChange'> & {
  onTrain?: (selection: ModelSelection) => void;
};

export function AlgorithmsStepHarness({ onTrain, ...props }: HarnessProps) {
  const [selection, setSelection] = useState(props.modelSelection);
  const n = entriesFromSelection(selection).length;
  return (
    <>
      <AlgorithmsStep {...props} modelSelection={selection} onChange={setSelection} />
      <button
        type="button"
        disabled={trainBlocker(props.task, selection, props.datasetRows) !== null}
        onClick={() =>
          onTrain?.(
            selectionFromEntries(
              selection,
              entriesFromSelection(selection),
              selection.forecast,
              selection.validation,
            ),
          )
        }
      >
        {`Train ${n} ${n === 1 ? 'algorithm' : 'algorithms'}`}
      </button>
    </>
  );
}
