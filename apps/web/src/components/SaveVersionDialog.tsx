/** Makes a version of the pipeline on purpose, with an optional message. */
import { useEffect, useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';

export function SaveVersionDialog({
  open,
  pending,
  error,
  nextVersion,
  onClose,
  onSave,
}: {
  open: boolean;
  pending: boolean;
  error: string | null;
  /** The number the new version will have. */
  nextVersion: number;
  onClose: () => void;
  onSave: (label: string) => void;
}) {
  const { t } = useTranslation('studio');
  const id = useId();
  const [label, setLabel] = useState('');
  useEffect(() => {
    if (open) setLabel('');
  }, [open]);
  return (
    <Dialog open={open} onClose={onClose} title={t('versions.saveAsTitle')} description={t('versions.saveAsBody')}>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          onSave(label);
        }}
      >
        <div>
          <label htmlFor={id} className="field">
            {t('versions.saveAsMessage')}
          </label>
          <input
            id={id}
            className="input"
            maxLength={140}
            value={label}
            placeholder={t('versions.saveAsPlaceholder')}
            onChange={(e) => setLabel(e.target.value)}
          />
        </div>
        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
        <div className="flex items-center justify-end gap-2 pt-2">
          <Button onClick={onClose} data-dialog-close>
            {t('actions.cancel', { ns: 'common' })}
          </Button>
          <Button type="submit" variant="primary" disabled={pending}>
            {t('versions.saveAsSubmit', { version: nextVersion })}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
