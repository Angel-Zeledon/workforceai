/** A short notice of what just changed, with Undo. Goes away on its own. */

import { useEffect } from 'react';
import { Undo2, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';

const VISIBLE_MS = 10_000;

export interface UndoToastProps {
  message: string;
  onUndo: () => void;
  onDismiss: () => void;
}

export function UndoToast({ message, onUndo, onDismiss }: UndoToastProps) {
  const { t } = useTranslation('studio');
  useEffect(() => {
    const timer = setTimeout(onDismiss, VISIBLE_MS);
    return () => clearTimeout(timer);
    // One timer per message, not per render of the parent.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [message]);

  return (
    <div
      role="status"
      data-testid="undo-toast"
      className="fixed inset-x-4 bottom-[84px] z-30 mx-auto flex w-fit max-w-[calc(100vw-2rem)] items-center gap-3 rounded-[12px] bg-ink-900 py-2 pl-4 pr-2 text-[13px] text-white shadow-lg dark:bg-ink-100 dark:text-ink-900 md:bottom-6"
    >
      <span className="min-w-0">{message}</span>
      <button
        type="button"
        onClick={onUndo}
        className="inline-flex shrink-0 items-center gap-1.5 rounded-[8px] px-2.5 py-1.5 font-semibold text-accent-300 hover:bg-white/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-400 dark:text-accent-700 dark:hover:bg-black/5"
      >
        <Undo2 size={14} aria-hidden />
        {t('undo.undo')}
      </button>
      <button
        type="button"
        onClick={onDismiss}
        aria-label={t('undo.dismiss')}
        className="flex h-8 w-8 shrink-0 items-center justify-center rounded-[8px] hover:bg-white/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-400 dark:hover:bg-black/5"
      >
        <X size={14} aria-hidden />
      </button>
    </div>
  );
}
