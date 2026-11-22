import { useId, useState, type ReactNode } from 'react';
import { ChevronRight } from 'lucide-react';
import { useTranslation } from 'react-i18next';

const STORAGE_PREFIX = 'mlflow.advanced.';

function readOpen(formId: string, fallback: boolean): boolean {
  try {
    const v = window.localStorage.getItem(STORAGE_PREFIX + formId);
    if (v === '1') return true;
    if (v === '0') return false;
  } catch {
    /* storage unavailable (private mode, blocked): fall back */
  }
  return fallback;
}

function writeOpen(formId: string, open: boolean): void {
  try {
    window.localStorage.setItem(STORAGE_PREFIX + formId, open ? '1' : '0');
  } catch {
    /* ignore */
  }
}

export interface AdvancedSectionProps {
  /** Stable id of the form; the open state is remembered per id. */
  formId: string;
  /** Overrides the default "Advanced options" label. */
  title?: string;
  /** Short hint shown next to the label. */
  hint?: string;
  defaultOpen?: boolean;
  className?: string;
  children: ReactNode;
}

/**
 * Collapsible block for rarely-used form options. The toggle is a native
 * button (Enter/Space), and the open state is remembered per form in
 * localStorage. Children stay mounted while collapsed so form state is kept.
 */
export function AdvancedSection({
  formId,
  title,
  hint,
  defaultOpen = false,
  className = '',
  children,
}: AdvancedSectionProps) {
  const { t } = useTranslation('common');
  const panelId = useId();
  const [open, setOpen] = useState(() => readOpen(formId, defaultOpen));

  function toggle() {
    setOpen((prev) => {
      writeOpen(formId, !prev);
      return !prev;
    });
  }

  return (
    <div data-testid="advanced-section" className={className}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={toggle}
        className="flex w-full items-center gap-2 rounded-md py-1 text-left text-sm font-medium text-ink-700 hover:text-ink-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 dark:text-ink-300 dark:hover:text-ink-50"
      >
        <ChevronRight
          className={`h-4 w-4 shrink-0 transition-transform ${open ? 'rotate-90' : ''}`}
          aria-hidden
        />
        <span>{title ?? t('advanced.title')}</span>
        {hint ? <span className="text-xs font-normal text-ink-500">{hint}</span> : null}
      </button>
      <div id={panelId} hidden={!open} className="mt-3 space-y-4">
        {children}
      </div>
    </div>
  );
}
