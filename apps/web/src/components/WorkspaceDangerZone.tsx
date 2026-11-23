import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Pencil, Trash2 } from 'lucide-react';
import { workspacesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { RenameDialog } from '@/components/RenameDialog';
import { TypedConfirmDialog } from '@/components/TypedConfirmDialog';
import { Button } from '@/components/ui/Button';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';

/**
 * Settings > General: rename the workspace and, further down, delete it.
 * Only workspace admins see it (the API enforces the same rule).
 */
export function WorkspaceDangerZone({ wsId }: { wsId: string }) {
  const { t } = useTranslation('workspaces');
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { isAdmin } = useWorkspaceAccess(wsId);
  const ws = useQuery({
    queryKey: ['workspaces', wsId],
    queryFn: () => workspacesApi.get(wsId),
    enabled: !!wsId,
  });
  const [renameOpen, setRenameOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);

  const rename = useMutation({
    mutationFn: (v: { name: string; description: string | null }) => workspacesApi.update(wsId, v),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ['workspaces'] });
      setRenameOpen(false);
    },
  });
  const remove = useMutation({
    mutationFn: () => workspacesApi.remove(wsId),
    onSuccess: async () => {
      setDeleteOpen(false);
      qc.removeQueries({ queryKey: ['workspaces', wsId] });
      await qc.invalidateQueries({ queryKey: ['workspaces'] });
      navigate('/workspaces', { replace: true });
    },
  });

  if (!isAdmin || !ws.data) return null;
  const name = ws.data.name;

  return (
    <section className="space-y-4">
      <SectionHeader title={t('danger.title')} description={t('danger.subtitle')} />
      <div className="card flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-sm font-medium text-ink-900 dark:text-ink-50">{t('danger.renameTitle')}</h3>
          <p className="hint">{t('danger.renameBody')}</p>
        </div>
        <Button
          icon={Pencil}
          onClick={() => {
            rename.reset();
            setRenameOpen(true);
          }}
        >
          {t('danger.renameButton')}
        </Button>
      </div>
      <div className="card flex flex-wrap items-center justify-between gap-3 border-danger-500/40">
        <div className="min-w-0">
          <h3 className="text-sm font-medium text-danger-700 dark:text-danger-500">
            {t('danger.deleteTitle')}
          </h3>
          <p className="hint">{t('danger.deleteBody')}</p>
        </div>
        <button
          type="button"
          className="btn-danger"
          onClick={() => {
            remove.reset();
            setDeleteOpen(true);
          }}
        >
          <Trash2 className="h-4 w-4" aria-hidden />
          {t('danger.deleteButton')}
        </button>
      </div>

      <RenameDialog
        open={renameOpen}
        onClose={() => setRenameOpen(false)}
        title={t('danger.renameDialogTitle')}
        initialName={name}
        initialDescription={ws.data.description}
        pending={rename.isPending}
        error={rename.error ? errorMessage(rename.error) : null}
        onSave={(v) => rename.mutate(v)}
      />
      <TypedConfirmDialog
        open={deleteOpen}
        onClose={() => setDeleteOpen(false)}
        title={t('danger.deleteDialogTitle', { name })}
        body={t('danger.deleteDialogBody')}
        expected={name}
        confirmLabel={t('danger.deleteConfirm')}
        pendingLabel={t('danger.deleting')}
        pending={remove.isPending}
        error={remove.error ? errorMessage(remove.error) : null}
        onConfirm={() => remove.mutate()}
      />
    </section>
  );
}
