import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Dialog } from '@/components/Dialog';

export interface ConfirmDialogProps {
  open: boolean;
  title: ReactNode;
  /** The consequence, in plain words. */
  body: ReactNode;
  /** Verb on the confirm button ("Revoke", "Delete"). */
  confirmLabel: ReactNode;
  /** Destructive confirm button (red). Default true: this is for irreversible actions. */
  danger?: boolean;
  pending?: boolean;
  /** Failure of the last attempt, shown inside the dialog. */
  error?: ReactNode;
  onConfirm: () => void;
  onClose: () => void;
}

/** The app's replacement for `window.confirm`: focus-trapped, Escape closes, translated. */
export function ConfirmDialog({
  open,
  title,
  body,
  confirmLabel,
  danger = true,
  pending = false,
  error,
  onConfirm,
  onClose,
}: ConfirmDialogProps) {
  const { t } = useTranslation('common');
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={title}
      size="sm"
      footer={
        <div className="flex justify-end gap-2">
          <button type="button" className="btn-secondary" onClick={onClose}>
            {t('actions.cancel')}
          </button>
          <button
            type="button"
            className={danger ? 'btn-danger' : 'btn-primary'}
            disabled={pending}
            onClick={onConfirm}
          >
            {confirmLabel}
          </button>
        </div>
      }
    >
      <p className="text-sm text-ink-700 dark:text-ink-200">{body}</p>
      {error && (
        <p role="alert" className="mt-3 text-sm text-danger-700 dark:text-danger-400">
          {error}
        </p>
      )}
    </Dialog>
  );
}
