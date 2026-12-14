import type { ComponentType, ReactNode } from 'react';
import { ArrowRight } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';

import { Button } from './Button';

export interface EmptyStateAction {
  label: string;
  /** Renders a link to this route. Otherwise `onClick` is used. */
  to?: string;
  onClick?: () => void;
  icon?: ComponentType<{ className?: string }>;
  disabled?: boolean;
}

export interface EmptyStateNextStep {
  label: string;
  to?: string;
  onClick?: () => void;
}

export interface EmptyStateProps {
  /** lucide icon component shown in the badge. */
  icon: ComponentType<{ className?: string }>;
  title: string;
  /** One sentence explaining what lives here. */
  description: ReactNode;
  /** The single primary action. */
  action?: EmptyStateAction;
  /**
   * Where the normal flow (data -> pipeline -> train -> compare -> deploy ->
   * monitor) continues after this page has content. Shown as a quiet
   * "Next step" link under the primary action.
   */
  nextStep?: EmptyStateNextStep;
  /** Extra block under the action (for example persona guidance). */
  extra?: ReactNode;
  className?: string;
}

/** Consistent empty state for list pages: icon, one sentence, one action. */
export function EmptyState({
  icon: Icon,
  title,
  description,
  action,
  nextStep,
  extra,
  className = '',
}: EmptyStateProps) {
  const { t } = useTranslation('common');
  return (
    <div
      data-testid="empty-state"
      role="status"
      className={`rounded-xl border border-dashed border-ink-300 bg-white px-6 py-10 text-center dark:border-ink-700 dark:bg-ink-900 ${className}`}
    >
      <div className="mx-auto mb-3 flex h-10 w-10 items-center justify-center rounded-[10px] bg-accent-50 text-accent-600 dark:bg-ink-800 dark:text-accent-400">
        <Icon className="h-5 w-5" aria-hidden />
      </div>
      <h3 className="text-sm font-semibold text-ink-900 dark:text-ink-50">{title}</h3>
      <p className="mx-auto mt-1 max-w-md text-sm text-ink-500">{description}</p>
      {action ? (
        <div className="mt-5 flex justify-center">
          {action.to ? (
            <Link
              to={action.to}
              className="inline-flex items-center justify-center gap-[7px] rounded-[9px] border border-accent-600 bg-accent-600 px-[13px] py-[7px] text-[13px] font-medium text-white shadow-[0_1px_2px_rgba(37,99,235,0.3)] transition-colors hover:border-accent-700 hover:bg-accent-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 focus-visible:ring-offset-2 dark:focus-visible:ring-offset-ink-950"
            >
              {action.icon ? <action.icon className="h-4 w-4 shrink-0" aria-hidden /> : null}
              {action.label}
            </Link>
          ) : (
            <Button
              variant="primary"
              icon={action.icon}
              disabled={action.disabled}
              onClick={action.onClick}
            >
              {action.label}
            </Button>
          )}
        </div>
      ) : null}
      {nextStep ? (
        <p data-testid="empty-state-next-step" className="mt-3 text-xs text-ink-500">
          <span>{t('emptyState.nextStep')}</span>{' '}
          {nextStep.to ? (
            <Link
              to={nextStep.to}
              className="inline-flex items-center gap-1 font-medium text-accent-600 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 dark:text-accent-400"
            >
              {nextStep.label}
              <ArrowRight className="h-3 w-3" aria-hidden />
            </Link>
          ) : (
            <button
              type="button"
              onClick={nextStep.onClick}
              className="inline-flex items-center gap-1 font-medium text-accent-600 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 dark:text-accent-400"
            >
              {nextStep.label}
              <ArrowRight className="h-3 w-3" aria-hidden />
            </button>
          )}
        </p>
      ) : null}
      {extra}
    </div>
  );
}
