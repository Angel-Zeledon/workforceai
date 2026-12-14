import { HelpLabel } from '@/components/ui/HelpLabel';
import { useEffect, useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Dialog } from '@/components/Dialog';

/** Rename + describe dialog shared by workspaces and projects. */
export function RenameDialog({
  open,
  onClose,
  title,
  initialName,
  initialDescription,
  pending,
  error,
  onSave,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  initialName: string;
  initialDescription: string | null;
  pending: boolean;
  error?: string | null;
  onSave: (values: { name: string; description: string | null }) => void;
}) {
  const { t } = useTranslation('common');
  const [name, setName] = useState(initialName);
  const [description, setDescription] = useState(initialDescription ?? '');
  const nameId = useId();
  const descId = useId();
  // Start from the current values every time the dialog opens.
  useEffect(() => {
    if (open) {
      setName(initialName);
      setDescription(initialDescription ?? '');
    }
  }, [open, initialName, initialDescription]);
  const trimmed = name.trim();
  const unchanged = trimmed === initialName && description.trim() === (initialDescription ?? '');
  return (
    <Dialog open={open} onClose={onClose} title={title}>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (trimmed && !unchanged) onSave({ name: trimmed, description: description.trim() || null });
        }}
      >
        <div>
          <HelpLabel htmlFor={nameId} help="workspace.rnName">
            {t('fields.name')}
          </HelpLabel>
          <input
            id={nameId}
            className="input"
            value={name}
            maxLength={128}
            onChange={(e) => setName(e.target.value)}
            autoFocus
            required
          />
        </div>
        <div>
          <HelpLabel htmlFor={descId} help="workspace.rnDescription">
            {t('fields.description')}
          </HelpLabel>
          <textarea
            id={descId}
            className="input resize-none"
            rows={3}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </div>
        {error ? (
          <p role="alert" className="error">
            {error}
          </p>
        ) : null}
        <div className="flex items-center justify-end gap-2 pt-2">
          <button type="button" onClick={onClose} className="btn-ghost">
            {t('actions.cancel')}
          </button>
          <button type="submit" className="btn-primary" disabled={pending || !trimmed || unchanged}>
            {t('actions.save')}
          </button>
        </div>
      </form>
    </Dialog>
  );
}
