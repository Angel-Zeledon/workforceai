/** What is wrong with a step, in one plain sentence. */

import { useCallback } from 'react';
import { useTranslation } from 'react-i18next';
import type { StepProblem } from './columnBoard.helpers';

export function useProblemText(): (problem: StepProblem) => string {
  const { t } = useTranslation('studio');
  return useCallback(
    (p) =>
      t(`problems.${p.kind}`, {
        columns: p.columns.join(', '),
        index: (p.byIndex ?? 0) + 1,
      }),
    [t],
  );
}
