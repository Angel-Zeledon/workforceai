import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { errorMessage } from '@/api/client';

/**
 * "Are you sure?" dialog for the automation pages, replacing the browser's
 * native `confirm()` (unstyled, and titled with the site's address). Shows
 * the request's error inline and stays open until it succeeds.
 */
export function ConfirmDeleteDialog({
  open,
  title,
  body,
  confirmLabel,
  pendingLabel,
  pending,
  error,
  onConfirm,
  onClose,
}: {
  open: boolean;
  title: string;
  body: ReactNode;
  confirmLabel: string;
  pendingLabel?: string;
  pending: boolean;
  error: unknown;
  onConfirm: () => void;
  onClose: () => void;
}) {
  const { t } = useTranslation('common');
  return (
    <Dialog open={open} onClose={onClose} title={title} description={body} size="sm">
      {error ? (
        <p role="alert" className="error mb-3">
          {errorMessage(error)}
        </p>
      ) : null}
      <div className="flex items-center justify-end gap-2">
        <Button variant="ghost" onClick={onClose}>
          {t('actions.cancel')}
        </Button>
        <button type="button" className="btn-danger" disabled={pending} onClick={onConfirm}>
          {pending && pendingLabel ? pendingLabel : confirmLabel}
        </button>
      </div>
    </Dialog>
  );
}
