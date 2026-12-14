/** Small shared pieces of the transform layer: field layout, error line, status pills, polling. */
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { localizeCode } from '@/api/errors';
import { HelpTip } from '@/components/ui/HelpTip';
import type { HelpId } from '@/components/ui/HelpTip';

export type TT = (key: string, options?: Record<string, unknown>) => string;

/** `t` for the transforms namespace without compile-time key checks (the catalogue tests check the keys). */
// eslint-disable-next-line react-refresh/only-export-components -- shared helper, same practice as the rest of the app
export function useT(): TT {
  const { t } = useTranslation('transforms');
  return t as unknown as TT;
}

export const inputCls =
  'w-full rounded-md border border-ink-300 bg-white px-2.5 py-1.5 text-[13px] text-ink-900 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 disabled:opacity-50 dark:border-ink-600 dark:bg-ink-900 dark:text-ink-50';

export const monoCls = `${inputCls} font-mono text-[12.5px] leading-5`;

/** A label, its "(?)" next to it (never inside the label), the control and an optional hint. */
export function Field({
  label,
  htmlFor,
  help,
  hint,
  children,
}: {
  label: string;
  htmlFor?: string;
  help?: HelpId;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <div className="space-y-1">
      <div className="flex items-center gap-1.5">
        <label htmlFor={htmlFor} className="text-[12.5px] font-medium text-ink-800 dark:text-ink-100">
          {label}
        </label>
        {help ? <HelpTip id={help} /> : null}
      </div>
      {children}
      {hint ? <p className="text-[11.5px] text-ink-500 dark:text-ink-400">{hint}</p> : null}
    </div>
  );
}

export function ErrorLine({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <p role="alert" className="text-[13px] text-red-600 dark:text-red-400">
      {errorMessage(error)}
    </p>
  );
}

/** A stored `error_code` as a sentence in the UI language. */
// eslint-disable-next-line react-refresh/only-export-components -- shared helper, same practice as the rest of the app
export function codeText(code: string | null | undefined, params?: Record<string, unknown> | null): string | null {
  return code ? (localizeCode(code, params ?? null, code) ?? code) : null;
}

// eslint-disable-next-line react-refresh/only-export-components -- shared helper, same practice as the rest of the app
export function statusPill(status: string | null | undefined): string {
  switch (status) {
    case 'succeeded':
    case 'ok':
    case 'fresh':
    case 'pass':
      return 'pill-success';
    case 'unchanged':
      return 'pill-neutral';
    case 'failed':
    case 'breached':
    case 'error':
    case 'stale':
    case 'fail':
      return 'pill-danger';
    case 'partial':
    case 'warn':
    case 'skipped':
      return 'pill-warn';
    case 'running':
    case 'queued':
    case 'pending':
      return 'pill-accent';
    default:
      return 'pill-neutral';
  }
}

export function Section({ title, help, children }: { title: string; help?: HelpId; children: ReactNode }) {
  return (
    <section className="space-y-3 rounded-lg border border-ink-200 p-4 dark:border-ink-700">
      <div className="flex items-center gap-1.5">
        <h3 className="text-[14px] font-semibold text-ink-900 dark:text-ink-50">{title}</h3>
        {help ? <HelpTip id={help} /> : null}
      </div>
      {children}
    </section>
  );
}

// eslint-disable-next-line react-refresh/only-export-components -- shared helper, same practice as the rest of the app
export const isActive = (s: string | undefined | null) => s === 'queued' || s === 'running';
