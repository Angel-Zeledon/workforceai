/** Send one tracked run (params, tags, metric history, final values) to Weights & Biases or Comet. */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useEffect, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { CheckCircle2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { connectionsApi } from '@/api/endpoints';
import { integrationsApi } from '@/api/integrations';
import type { RunExported } from '@/api/integrations';
import { errorMessage } from '@/api/client';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { Select } from '@/components/ui/Select';
import { WithHelp } from '@/components/ui/HelpTip';

export interface ExportRunDialogProps {
  workspaceId: string;
  runId: string;
  open: boolean;
  onClose: () => void;
}

export function ExportRunDialog({ workspaceId, runId, open, onClose }: ExportRunDialogProps) {
  const { t } = useTranslation('runs');
  const [connectionId, setConnectionId] = useState('');
  const [project, setProject] = useState('');
  const [entity, setEntity] = useState('');
  const [done, setDone] = useState<RunExported | null>(null);

  useEffect(() => {
    if (open) setDone(null);
  }, [open, runId]);

  const connections = useQuery({
    queryKey: ['connections', workspaceId],
    queryFn: () => connectionsApi.list(workspaceId),
    enabled: open,
  });
  const trackers = (connections.data ?? []).filter((c) => c.kind === 'wandb' || c.kind === 'comet');
  const chosen = trackers.find((c) => c.id === connectionId);

  const send = useMutation({
    mutationFn: () =>
      integrationsApi.exportRun(workspaceId, runId, {
        connection_id: connectionId,
        project: project.trim(),
        entity: entity.trim() || null,
      }),
    onSuccess: setDone,
  });
  // W&B needs an entity (or one saved on the connection); Comet falls back to its own workspace.
  const ready = !!chosen && !!project.trim();

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t('trackerExport.title')}
      description={t('trackerExport.description')}
    >
      <div className="space-y-4">
        <div>
          <span className="field">
            <WithHelp id="data.trackerExport">{t('trackerExport.connection')}</WithHelp>
          </span>
          <Select
            aria-label={t('trackerExport.connection')}
            value={connectionId}
            onChange={setConnectionId}
            options={[
              { value: '', label: t('trackerExport.pickConnection') },
              ...trackers.map((c) => ({ value: c.id, label: `${c.name} (${c.kind === 'wandb' ? 'W&B' : 'Comet'})` })),
            ]}
          />
          {connections.data && trackers.length === 0 && (
            <p className="mt-1 text-xs text-ink-500">{t('trackerExport.noConnection')}</p>
          )}
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <HelpLabel help="data.trackerExport" label=<span className="field">{t('trackerExport.project')}</span> className="block">
            <input className="input w-full" value={project} maxLength={128} onChange={(e) => setProject(e.target.value)} />
          </HelpLabel>
          <HelpLabel help="data.trackerExport" label=<span className="field">{t('trackerExport.entity')}</span> className="block">
            <input className="input w-full" value={entity} maxLength={128} onChange={(e) => setEntity(e.target.value)} />
          </HelpLabel>
        </div>
        <p className="text-xs text-ink-500">{t('trackerExport.note')}</p>
        {send.error && (
          <p role="alert" className="error">
            {errorMessage(send.error)}
          </p>
        )}
        {done && (
          <p role="status" className="inline-flex items-center gap-1.5 text-sm text-emerald-700 dark:text-emerald-400">
            <CheckCircle2 className="h-4 w-4" aria-hidden />
            {done.url ? (
              <a className="underline" href={done.url} target="_blank" rel="noreferrer">
                {t('trackerExport.done', { points: done.points })}
              </a>
            ) : (
              t('trackerExport.done', { points: done.points })
            )}
          </p>
        )}
        <div className="flex items-center justify-end gap-2 pt-2">
          <Button variant="ghost" onClick={onClose}>
            {done ? t('trackerExport.close') : t('trackerExport.cancel')}
          </Button>
          <Button variant="primary" disabled={!ready || send.isPending || !!done} onClick={() => send.mutate()}>
            {send.isPending ? t('trackerExport.sending') : t('trackerExport.send')}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
