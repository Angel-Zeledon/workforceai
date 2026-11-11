import { Check } from 'lucide-react';
import { Link } from 'react-router-dom';

export type StepperStep = 'data' | 'transforms' | 'algorithms' | 'results';

const STEPS: { id: StepperStep; label: string }[] = [
  { id: 'data', label: 'Data' },
  { id: 'transforms', label: 'Transforms' },
  { id: 'algorithms', label: 'Algorithms' },
  { id: 'results', label: 'Results' },
];

export interface StepperProps {
  current: StepperStep;
  /** Results link target; the step is plain text when absent. */
  resultsHref?: string | null;
}

/** Presentational Data, Transforms, Algorithms, Results stepper. */
export function Stepper({ current, resultsHref }: StepperProps) {
  const currentIdx = STEPS.findIndex((s) => s.id === current);
  return (
    <ol aria-label="Pipeline steps" className="flex flex-wrap items-center gap-1.5 text-[13px]">
      {STEPS.map((s, i) => {
        const done = i < currentIdx;
        const on = i === currentIdx;
        const inner = (
          <>
            <span
              className={`flex h-5 w-5 items-center justify-center rounded-full border text-[11px] ${
                done
                  ? 'border-ink-900 bg-ink-900 text-white dark:border-ink-100 dark:bg-ink-100 dark:text-ink-900'
                  : on
                    ? 'border-accent-600 text-accent-600 shadow-[0_0_0_3px_#dbeafe] dark:shadow-[0_0_0_3px_rgba(37,99,235,0.3)]'
                    : 'border-ink-300 dark:border-ink-600'
              }`}
            >
              {done ? <Check className="h-[11px] w-[11px]" strokeWidth={3} aria-hidden /> : i + 1}
            </span>
            {s.label}
          </>
        );
        const textCls = on
          ? 'font-medium text-ink-900 dark:text-ink-50'
          : done
            ? 'text-ink-600 dark:text-ink-300'
            : 'text-ink-400';
        return (
          <li key={s.id} className="flex items-center gap-1.5">
            {i > 0 && <span aria-hidden className="h-px w-7 bg-ink-200 dark:bg-ink-700" />}
            {s.id === 'results' && resultsHref ? (
              <Link
                to={resultsHref}
                className="flex items-center gap-[7px] text-ink-600 hover:text-ink-900 dark:text-ink-300 dark:hover:text-ink-50"
              >
                {inner}
              </Link>
            ) : (
              <span
                aria-current={on ? 'step' : undefined}
                className={`flex items-center gap-[7px] ${textCls}`}
              >
                {inner}
              </span>
            )}
          </li>
        );
      })}
    </ol>
  );
}
