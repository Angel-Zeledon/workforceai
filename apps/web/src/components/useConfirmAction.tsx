import { useCallback, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { ConfirmDialog } from '@/components/ConfirmDialog';

export type ConfirmKind = 'delete' | 'remove' | 'revoke' | 'archive' | 'stop';

export interface ConfirmRequest {
  /** Picks the default title, consequence and button verb (`common:confirm.<kind>.*`). */
  kind?: ConfirmKind;
  /** What is affected; shown in the title. */
  name?: string;
  /** Overrides the default title / consequence / button verb. */
  title?: ReactNode;
  body?: ReactNode;
  confirmLabel?: ReactNode;
  danger?: boolean;
  onConfirm: () => void;
}

/**
 * Replacement for `window.confirm` and for one-click destructive buttons:
 * `ask({ kind: 'delete', name, onConfirm })` opens the app's ConfirmDialog;
 * render `dialog` once in the component.
 */
export function useConfirmAction(): { ask: (req: ConfirmRequest) => void; dialog: ReactNode } {
  const { t } = useTranslation('common');
  const [req, setReq] = useState<ConfirmRequest | null>(null);
  const close = useCallback(() => setReq(null), []);
  const kind = req?.kind ?? 'delete';
  const name = req?.name ?? t('confirm.thisItem');
  const dialog = (
    <ConfirmDialog
      open={req !== null}
      title={req?.title ?? t(`confirm.${kind}.title`, { name })}
      body={req?.body ?? t(`confirm.${kind}.body`)}
      confirmLabel={req?.confirmLabel ?? t(`confirm.${kind}.action`)}
      danger={req?.danger ?? true}
      onConfirm={() => {
        const run = req?.onConfirm;
        setReq(null);
        run?.();
      }}
      onClose={close}
    />
  );
  return { ask: setReq, dialog };
}
