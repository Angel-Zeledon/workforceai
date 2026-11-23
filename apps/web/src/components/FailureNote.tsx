/**
 * A stored training failure, in the interface language.
 *
 * `Run.error` / `Trial.error` are raw Python text ("ValueError: Input contains
 * NaN"). The API adds a stable `error_code` (+ `error_params`), so the user
 * sees a plain headline and a hint, and the raw text stays one click away under
 * "Technical details". A row from an older API (no code) shows the raw text as
 * the headline, as before.
 */
import { useTranslation } from 'react-i18next';
import { localizeCode } from '@/api/errors';

export interface FailureNoteProps {
  error: string | null | undefined;
  code?: string | null;
  params?: Record<string, unknown> | null;
  className?: string;
  /** Shown when there is no error text at all. */
  fallback?: string;
}

export function FailureNote({ error, code, params, className = '', fallback }: FailureNoteProps) {
  const { t, i18n } = useTranslation('runs');
  const raw = error?.trim() || null;
  const known = !!code && i18n.exists(`runs:failure.${code}.title`);
  if (!raw && !fallback) return null;
  if (!known && code && i18n.exists(`errors:codes.${code}`)) {
    // An engine-coded failure (`errors:codes.*`) has no per-failure hint, only
    // a localized sentence; the raw text stays under "Technical details".
    return (
      <div className={className}>
        <p className="break-words font-medium">{localizeCode(code, params, raw)}</p>
        {raw && (
          <details className="mt-1 text-[11px]">
            <summary className="cursor-pointer">{t('eventLog.technicalDetails')}</summary>
            <pre className="mt-1 whitespace-pre-wrap break-words font-mono">{raw}</pre>
          </details>
        )}
      </div>
    );
  }
  if (!known) {
    return <p className={`break-words ${className}`}>{raw ?? fallback}</p>;
  }
  const tt = t as unknown as (key: string, o?: Record<string, unknown>) => string;
  const hint = tt(`failure.${code}.hint`, { ...(params ?? {}), defaultValue: '' });
  return (
    <div className={className}>
      <p className="break-words font-medium">
        {tt(`failure.${code}.title`, { ...(params ?? {}) })}
      </p>
      {hint && <p className="mt-0.5 break-words opacity-90">{hint}</p>}
      {raw && (
        <details className="mt-1 text-[11px]">
          <summary className="cursor-pointer">{t('eventLog.technicalDetails')}</summary>
          <pre className="mt-1 whitespace-pre-wrap break-words font-mono">{raw}</pre>
        </details>
      )}
    </div>
  );
}
