/**
 * "Better on desktop" notice for the heavy editors (pipeline studio, SQL
 * editor, semantic model). Shown only below `md`; the editor stays usable (it
 * scrolls), the hint just sets expectations. Dismissal lasts for the session.
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Monitor, X } from 'lucide-react';

export function DesktopHint({ id }: { id: string }) {
  const { t } = useTranslation();
  const key = `pycaret.desktopHint.${id}`;
  const [hidden, setHidden] = useState(() => {
    try {
      return sessionStorage.getItem(key) === '1';
    } catch {
      return false;
    }
  });
  if (hidden) return null;
  return (
    <div
      role="note"
      data-testid="desktop-hint"
      className="flex items-start gap-2.5 rounded-lg border border-accent-200 bg-accent-50 p-3 text-[13px] text-ink-700 dark:border-accent-500/30 dark:bg-accent-500/10 dark:text-ink-200 md:hidden"
    >
      <Monitor size={16} className="mt-0.5 shrink-0 text-accent-600" aria-hidden />
      <p className="min-w-0 flex-1">
        <span className="font-semibold">{t('pwa.desktopHint')}. </span>
        {t('pwa.desktopHintBody')}
      </p>
      <button
        type="button"
        aria-label={t('actions.close')}
        onClick={() => {
          try {
            sessionStorage.setItem(key, '1');
          } catch {
            /* ignore */
          }
          setHidden(true);
        }}
        className="-m-2 inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-md text-ink-500 hover:bg-ink-100 dark:hover:bg-ink-800"
      >
        <X size={16} aria-hidden />
      </button>
    </div>
  );
}
