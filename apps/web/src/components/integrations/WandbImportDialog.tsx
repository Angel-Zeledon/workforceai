/**
 * Bring runs of a Weights & Biases project in as tracked runs (params, tags, metric history, summary).
 * Already imported runs are skipped, so the import can be repeated. Server caps: runs per call and
 * points per run (thinned evenly). Files and artifacts are not downloaded.
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckCircle2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { connectionsApi, projectsApi } from '@/api/endpoints';
import { integrationsApi } from '@/api/integrations';
import type { RunImportReport } from '@/api/integrations';
import { errorMessage } from '@/api/client';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { Select } from '@/components/ui/Select';
import { WithHelp } from '@/components/ui/HelpTip';
import { formatInteger } from '@/i18n/format';

export interface WandbImportDialogProps {
  workspaceId: string;
  open: boolean;
  onClose: () => void;
  /** Preselect the receiving project. */
  projectId?: string;
  onImported?: (report: RunImportReport) => void;
}

export function WandbImportDialog({ workspaceId, open, onClose, projectId, onImported }: WandbImportDialogProps) {
  const { t } = useTranslation('data');
  const qc = useQueryClient();
  const [connectionId, setConnectionId] = useState('');
  const [entity, setEntity] = useState('');
  const [wbProject, setWbProject] = useState('');
  const [target, setTarget] = useState(projectId ?? '');
  const [limit, setLimit] = useState('50');
  const [report, setReport] = useState<RunImportReport | null>(null);

  useEffect(() => {
    if (open) {
      setReport(null);
      setWbProject('');
      setTarget(projectId ?? '');
    }
  }, [open, projectId]);

  const connections = useQuery({
    queryKey: ['connections', workspaceId],
    queryFn: () => connectionsApi.list(workspaceId),
    enabled: open,
  });
  const tokens = (connections.data ?? []).filter((c) => c.kind === 'wandb');
  const ours = useQuery({
    queryKey: ['projects', workspaceId],
    queryFn: () => projectsApi.list(workspaceId),
    enabled: open,
  });

  const projects = useMutation({
    mutationFn: () => integrationsApi.wandbProjects(workspaceId, connectionId, entity.trim() || undefined),
    onSuccess: (r) => {
      const first = r.projects[0];
      if (first) {
        setWbProject(first.name);
        if (!entity.trim()) setEntity(first.entity);
      }
    },
  });

  const importMut = useMutation({
    mutationFn: () =>
      integrationsApi.wandbImport(workspaceId, {
        connection_id: connectionId,
        entity: entity.trim(),
        project: wbProject,
        project_id: target,
        limit: Math.max(1, Math.min(500, Number.parseInt(limit, 10) || 50)),
      }),
    onSuccess: (r) => {
      setReport(r);
      void qc.invalidateQueries({ queryKey: ['workspace-runs', workspaceId] });
      void qc.invalidateQueries({ queryKey: ['project-runs'] });
      onImported?.(r);
    },
  });

  const list = projects.data?.projects ?? [];
  const ready = !!connectionId && !!entity.trim() && !!wbProject && !!target;

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t('integrations.wandb.title')}
      description={t('integrations.wandb.description')}
      size="lg"
    >
      <div className="space-y-4">
        <div>
          <span className="field">
            <WithHelp id="data.wandbKey">{t('integrations.wandb.connection')}</WithHelp>
          </span>
          <Select
            aria-label={t('integrations.wandb.connection')}
            value={connectionId}
            onChange={(v) => {
              setConnectionId(v);
              setWbProject('');
              projects.reset();
            }}
            options={[
              { value: '', label: t('integrations.wandb.pickConnection') },
              ...tokens.map((c) => ({ value: c.id, label: c.name })),
            ]}
          />
          {connections.data && tokens.length === 0 && (
            <p className="mt-1 text-xs text-ink-500">{t('integrations.wandb.noConnection')}</p>
          )}
        </div>

        <div className="flex flex-wrap items-end gap-2">
          <HelpLabel help="data.wandbEntity" label=<span className="field">{t('integrations.wandb.entity')}</span> className="block min-w-0 flex-1">
            <input
              className="input w-full"
              value={entity}
              maxLength={128}
              onChange={(e) => setEntity(e.target.value)}
              placeholder={t('integrations.wandb.entityPlaceholder')}
            />
          </HelpLabel>
          <Button onClick={() => projects.mutate()} disabled={!connectionId || projects.isPending}>
            {projects.isPending ? t('integrations.wandb.listing') : t('integrations.wandb.list')}
          </Button>
        </div>
        {projects.error && (
          <p role="alert" className="error">
            {errorMessage(projects.error)}
          </p>
        )}
        {projects.data && list.length === 0 && (
          <p className="text-sm text-ink-500">{t('integrations.wandb.noProjects')}</p>
        )}

        {list.length > 0 && (
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <span className="field">{t('integrations.wandb.project')}</span>
              <Select
                aria-label={t('integrations.wandb.project')}
                value={wbProject}
                onChange={setWbProject}
                options={list.map((p) => ({ value: p.name, label: p.name }))}
              />
            </div>
            <div>
              <span className="field">{t('integrations.wandb.target')}</span>
              <Select
                aria-label={t('integrations.wandb.target')}
                value={target}
                onChange={setTarget}
                options={[
                  { value: '', label: t('integrations.wandb.pickTarget') },
                  ...(ours.data ?? []).map((p) => ({ value: p.id, label: p.name })),
                ]}
              />
            </div>
            <HelpLabel help="data.wandbCaps" label={<span className="field">
                {t('integrations.wandb.limit')}
              </span>} className="block">
<input
                className="input w-full"
                inputMode="numeric"
                value={limit}
                onChange={(e) => setLimit(e.target.value.replace(/[^0-9]/g, ''))}
              />
</HelpLabel>
          </div>
        )}
        <p className="text-xs text-ink-500">{t('integrations.wandb.note')}</p>

        {importMut.error && (
          <p role="alert" className="error">
            {errorMessage(importMut.error)}
          </p>
        )}
        {importMut.isPending && <p className="text-xs text-ink-500">{t('integrations.wandb.importing')}</p>}
        {report && (
          <div role="status" className="space-y-1 text-sm">
            <p className="inline-flex items-center gap-1.5 text-emerald-700 dark:text-emerald-400">
              <CheckCircle2 className="h-4 w-4" aria-hidden />
              {t('integrations.wandb.done', {
                imported: formatInteger(report.imported),
                skipped: formatInteger(report.skipped),
                failed: formatInteger(report.failed),
              })}
            </p>
            {report.truncated && <p className="text-xs text-ink-500">{t('integrations.wandb.truncated')}</p>}
          </div>
        )}

        <div className="flex items-center justify-end gap-2 pt-2">
          <Button variant="ghost" onClick={onClose}>
            {report ? t('integrations.close') : t('actions.cancel', { ns: 'common' })}
          </Button>
          <Button
            variant="primary"
            disabled={!ready || importMut.isPending}
            title={!ready ? t('integrations.wandb.needAll') : undefined}
            onClick={() => importMut.mutate()}
          >
            {importMut.isPending ? t('integrations.wandb.importing') : t('integrations.wandb.import')}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
