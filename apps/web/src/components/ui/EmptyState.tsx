import type { ComponentType, ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';

import { Button } from './Button';

export interface EmptyStateAction {
  label: string;
  /** Navigate to a route. Takes precedence over `onClick`. */
  to?: string;
  onClick?: () => void;
  icon?: ComponentType<{ className?: string }>;
  disabled?: boolean;
}

export interface EmptyStateProps {
  /** lucide icon component shown in the badge. */
  icon: ComponentType<{ className?: string }>;
  title: string;
  /** One sentence explaining what lives here. */
  description: ReactNode;
  /** The single primary action. */
  action?: EmptyStateAction;
  className?: string;
}

/** Consistent empty state for list pages: icon, one sentence, one action. */
export function EmptyState({
  icon: Icon,
  title,
  description,
  action,
  className = '',
}: EmptyStateProps) {
  const navigate = useNavigate();
  return (
    <div
      data-testid="empty-state"
      className={`rounded-xl border border-dashed border-ink-300 bg-white px-6 py-10 text-center dark:border-ink-700 dark:bg-ink-900 ${className}`}
    >
      <div className="mx-auto mb-3 flex h-10 w-10 items-center justify-center rounded-[10px] bg-accent-50 text-accent-600 dark:bg-ink-800 dark:text-accent-400">
        <Icon className="h-5 w-5" />
      </div>
      <h3 className="text-sm font-semibold text-ink-900 dark:text-ink-50">{title}</h3>
      <p className="mx-auto mt-1 max-w-md text-sm text-ink-500">{description}</p>
      {action ? (
        <div className="mt-5 flex justify-center">
          <Button
            variant="primary"
            icon={action.icon}
            disabled={action.disabled}
            onClick={() => (action.to ? navigate(action.to) : action.onClick?.())}
          >
            {action.label}
          </Button>
        </div>
      ) : null}
    </div>
  );
}
