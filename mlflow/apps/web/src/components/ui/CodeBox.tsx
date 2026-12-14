import type { ReactNode } from 'react';

export interface CodeBoxProps {
  children?: ReactNode;
  /** Tighter padding, for dense contexts such as expanded table rows. */
  compact?: boolean;
  /**
   * The content is raw data (JSON, a token), not UI copy: mark it so the
   * i18n raw-literal check skips it.
   */
  raw?: boolean;
  className?: string;
}

/**
 * Monospace `<pre>` panel for raw values: suggested-config JSON, audit
 * payloads, one-time tokens. Inset surface in both themes.
 */
export function CodeBox({ children, compact = false, raw = false, className = '' }: CodeBoxProps) {
  return (
    <pre
      data-i18n-ignore={raw || undefined}
      className={`overflow-x-auto rounded border border-ink-200 bg-white font-mono text-xs text-ink-900 dark:border-ink-800 dark:bg-ink-950 dark:text-ink-50 ${compact ? 'p-2' : 'p-3'} ${className}`}
    >
      {children}
    </pre>
  );
}
