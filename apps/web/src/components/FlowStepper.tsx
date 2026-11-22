/**
 * Project workflow stepper (spec 2.6 / mockup `.stepper`):
 * data -> pipeline -> train -> compare -> deploy -> monitor.
 *
 * The step logic (`deriveFlow`) lives in `flowSteps.ts`.
 */

import { Link } from 'react-router-dom';
import { Check } from 'lucide-react';
import { useTranslation } from 'react-i18next';

import type { FlowStepInfo, FlowStepKey } from './flowSteps';

export interface FlowStepperProps {
  steps: readonly FlowStepInfo[];
  /** Where each step leads; a step without a target renders as plain text. */
  hrefs?: Partial<Record<FlowStepKey, string>>;
  className?: string;
}

export function FlowStepper({ steps, hrefs = {}, className = '' }: FlowStepperProps) {
  const { t } = useTranslation('workspaces');
  return (
    <ol
      aria-label={t('flow.aria')}
      className={`flex flex-wrap items-center gap-x-1.5 gap-y-2 text-[13px] ${className}`}
    >
      {steps.map((s, i) => {
        const label = t(`flow.steps.${s.key}`);
        const circle =
          s.state === 'done'
            ? 'border-ink-900 bg-ink-900 text-white dark:border-ink-50 dark:bg-ink-50 dark:text-ink-900'
            : s.state === 'next'
              ? 'border-accent-600 text-accent-600 ring-[3px] ring-accent-600/20 dark:border-accent-400 dark:text-accent-400'
              : 'border-ink-300 text-ink-500 dark:border-ink-600 dark:text-ink-400';
        const text =
          s.state === 'next'
            ? 'font-medium text-ink-900 dark:text-ink-50'
            : s.state === 'done'
              ? 'text-ink-700 dark:text-ink-300'
              : 'text-ink-500 dark:text-ink-400';
        const inner = (
          <>
            <span
              data-testid={`flow-${s.key}`}
              data-state={s.state}
              className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full border text-[11px] ${circle}`}
            >
              {s.state === 'done' ? <Check className="h-3 w-3" strokeWidth={3} aria-hidden /> : i + 1}
            </span>
            <span className={text}>{label}</span>
            <span className="sr-only">{t(`flow.state.${s.state}`)}</span>
          </>
        );
        const href = hrefs[s.key];
        return (
          <li key={s.key} className="flex items-center gap-1.5" aria-current={s.state === 'next' ? 'step' : undefined}>
            {href ? (
              <Link to={href} className="flex items-center gap-1.5 rounded-md hover:underline">
                {inner}
              </Link>
            ) : (
              <span className="flex items-center gap-1.5">{inner}</span>
            )}
            {i < steps.length - 1 ? (
              <span aria-hidden className="mx-1 hidden h-px w-5 bg-ink-300 dark:bg-ink-700 sm:block" />
            ) : null}
          </li>
        );
      })}
    </ol>
  );
}
