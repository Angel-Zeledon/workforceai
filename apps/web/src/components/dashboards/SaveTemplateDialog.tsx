/** Keep a dashboard as a template of the workspace (its data source becomes a placeholder to map later). */
import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { dashboardsDepthApi } from '@/api/dashboardsDepth';
import { Dialog } from '@/components/Dialog';
import { HelpLabel } from '@/components/workspace/HelpLabel';

export function SaveTemplateDialog({ open, workspaceId, dashboardId, defaultName, onClose }: { open: boolean; workspaceId: string; dashboardId: string; defaultName: string; onClose: () => void }) {
  const { t } = useTranslation('dashboardsDepth');
  const { t: tc } = useTranslation('common');
  const qc = useQueryClient();
  const [name, setName] = useState(defaultName);
  const [description, setDescription] = useState('');
  const [done, setDone] = useState(false);
  const save = useMutation({
    mutationFn: () => dashboardsDepthApi.templates.save(workspaceId, { name: name.trim(), ...(description.trim() ? { description: description.trim() } : {}), dashboard_id: dashboardId }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['dashboard-templates', workspaceId] });
      setDone(true);
    },
  });
  const close = () => {
    setDone(false);
    save.reset();
    onClose();
  };
  return (
    <Dialog
      open={open}
      onClose={close}
      size="sm"
      title={t('saveTemplate.title')}
      footer={
        <div className="flex justify-end gap-2">
          <button type="button" className="btn-secondary" onClick={close}>
            {done ? tc('actions.close') : tc('actions.cancel')}
          </button>
          {!done ? (
            <button type="button" className="btn-primary" disabled={!name.trim() || save.isPending} onClick={() => save.mutate()}>
              {t('saveTemplate.save')}
            </button>
          ) : null}
        </div>
      }
    >
      {done ? (
        <p role="status" className="text-sm text-success-700 dark:text-success-400">
          {t('saveTemplate.done', { name: name.trim() })}
        </p>
      ) : (
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (name.trim() && !save.isPending) save.mutate();
          }}
        >
          <p className="text-xs text-ink-500">{t('saveTemplate.hint')}</p>
          <div>
            <HelpLabel htmlFor="tpl-name" help="bidash.saveTemplate">
              {t('saveTemplate.name')}
            </HelpLabel>
            <input id="tpl-name" className="input w-full" maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <div>
            <HelpLabel htmlFor="tpl-desc" help="bidash.templateDescription">
              {t('saveTemplate.description')}
            </HelpLabel>
            <input id="tpl-desc" className="input w-full" maxLength={300} value={description} onChange={(e) => setDescription(e.target.value)} />
          </div>
          {save.isError ? (
            <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
              {errorMessage(save.error)}
            </p>
          ) : null}
        </form>
      )}
    </Dialog>
  );
}
