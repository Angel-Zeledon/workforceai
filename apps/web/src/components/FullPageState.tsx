import type { ReactNode } from 'react';
import { Loader2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';

/**
 * Full-viewport loading state shown while the app decides where the user
 * belongs (setup status, session restore). Nothing behind it renders, so no
 * protected page fires API calls before auth is known.
 */
export function FullPageLoader({ label }: { label?: string }) {
  const { t } = useTranslation();
  return (
    <div
      role="status"
      aria-live="polite"
      aria-label={label ?? t('app.loadingAria')}
      className="min-h-screen flex flex-col items-center justify-center gap-3 bg-[#f7f7f8] text-ink-500 dark:bg-ink-950 dark:text-ink-400"
    >
      <span
        aria-hidden
        className="block h-9 w-9 rounded-[10px]"
        style={{ background: 'linear-gradient(135deg, #2563eb, #06b6d4)' }}
      />
      <Loader2 size={18} aria-hidden className="animate-spin motion-reduce:animate-none" />
      {label && <p className="text-sm">{label}</p>}
    </div>
  );
}

/** Full-viewport card for app-level states (server unreachable, crash, 404). */
export function FullPageMessage({
  icon,
  eyebrow,
  title,
  body,
  children,
  role,
}: {
  icon?: ReactNode;
  eyebrow?: string;
  title: string;
  body?: ReactNode;
  children?: ReactNode;
  role?: 'alert';
}) {
  return (
    <div className="min-h-screen flex items-center justify-center bg-[#f7f7f8] px-4 py-10 dark:bg-ink-950">
      <div
        role={role}
        className="w-full max-w-[440px] rounded-[14px] border border-[#ececef] bg-white p-6 text-center shadow-soft-1 dark:border-ink-800 dark:bg-ink-900 sm:p-8"
      >
        {icon && (
          <div className="mx-auto mb-4 flex h-11 w-11 items-center justify-center rounded-[12px] bg-accent-50 text-accent-600 dark:bg-accent-950 dark:text-accent-400">
            {icon}
          </div>
        )}
        {eyebrow && (
          <p className="text-xs font-semibold uppercase tracking-wider text-ink-500 dark:text-ink-400">
            {eyebrow}
          </p>
        )}
        <h1 className="mt-1 text-xl font-semibold tracking-tight text-ink-900 dark:text-ink-50">
          {title}
        </h1>
        {body && <div className="mt-2 text-sm text-ink-500 dark:text-ink-400">{body}</div>}
        {children && (
          <div className="mt-6 flex flex-col-reverse items-stretch justify-center gap-2 sm:flex-row sm:items-center">
            {children}
          </div>
        )}
      </div>
    </div>
  );
}
