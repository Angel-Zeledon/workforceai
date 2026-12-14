/** On-call runbooks: what to do when an SLO breach or a monitoring alert fires. */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { BookOpen, Pencil, Plus, Trash2 } from 'lucide-react';
import { errorMessage } from '@/api/errors';
import { fleetApi, type Runbook, type RunbookBody } from '@/api/fleet';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { Dialog } from '@/components/Dialog';
import { PlanLimitNotice } from '@/components/PlanLimitNotice';
import { Button } from '@/components/ui/Button';
import { HelpLabel } from '@/components/ui/HelpLabel';
import { WithHelp } from '@/components/ui/HelpTip';
import { HINT, INPUT } from './fleetUi';

const MATCHES = ['slo_breach', 'monitor:*', '*'] as const;

export function RunbooksPanel({
  wsId,
  canWrite,
  deploymentId,
}: {
  wsId: string;
  canWrite: boolean;
  /** Only this endpoint's runbooks and the workspace-wide ones (detail view). */
  deploymentId?: string;
}) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const key = ['runbooks', wsId, deploymentId ?? null] as const;
  const list = useQuery({
    queryKey: key,
    queryFn: () => fleetApi.runbooks(wsId, deploymentId ? { deployment_id: deploymentId } : undefined),
    enabled: !!wsId,
  });
  const [editing, setEditing] = useState<Runbook | 'new' | null>(null);
  const [removing, setRemoving] = useState<Runbook | null>(null);
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['runbooks', wsId] });
    void qc.invalidateQueries({ queryKey: ['fleet', wsId] });
  };
  const remove = useMutation({
    mutationFn: (id: string) => fleetApi.removeRunbook(id),
    onSuccess: () => {
      setRemoving(null);
      refresh();
    },
  });
  const items = list.data?.items ?? [];
  const cap = list.data?.limit ?? null;

  return (
    <section className="space-y-2" aria-label={t('fleet.runbooks.title')}>
      <div className="flex flex-wrap items-center gap-3">
        <h3 className="flex items-center gap-1.5 text-sm font-semibold text-ink-900 dark:text-ink-50">
          <BookOpen size={14} aria-hidden className="text-ink-500" />
          <WithHelp id="deploy.runbook">{t('fleet.runbooks.title')}</WithHelp>
        </h3>
        {canWrite && (
          <Button icon={Plus} disabled={cap != null && items.length >= cap && !deploymentId} onClick={() => setEditing('new')}>
            {t('fleet.runbooks.add')}
          </Button>
        )}
        {cap != null && <span className={HINT}>{t('fleet.runbooks.limit', { used: items.length, max: cap })}</span>}
      </div>
      {list.error && <p className="error">{errorMessage(list.error)}</p>}
      {list.data && items.length === 0 && <p className={HINT}>{t('fleet.runbooks.empty')}</p>}
      <ul className="space-y-2">
        {items.map((r) => (
          <li key={r.id} className="card space-y-1">
            <div className="flex flex-wrap items-center gap-x-3">
              <span className="font-medium text-ink-900 dark:text-ink-50">{r.title}</span>
              <span className="pill-neutral">{t(`fleet.runbooks.match.${matchKind(r.match)}`, { metric: r.match.replace('monitor:', '') })}</span>
              {r.deployment_id == null && <span className={HINT}>{t('fleet.runbooks.workspaceWide')}</span>}
              {r.owner && <span className={HINT}>{t('fleet.runbooks.owner', { owner: r.owner })}</span>}
              {canWrite && (
                <span className="ml-auto flex gap-1">
                  <Button variant="ghost" icon={Pencil} aria-label={t('fleet.runbooks.edit', { title: r.title })} onClick={() => setEditing(r)} />
                  <Button variant="ghost" icon={Trash2} aria-label={t('fleet.runbooks.remove', { title: r.title })} onClick={() => setRemoving(r)} />
                </span>
              )}
            </div>
            {r.steps.length > 0 && (
              <ol className="list-decimal space-y-0.5 pl-5 text-[13px] text-ink-700 dark:text-ink-200">
                {r.steps.map((s, i) => (
                  <li key={i}>{s}</li>
                ))}
              </ol>
            )}
            {r.url && (
              <a href={r.url} target="_blank" rel="noreferrer noopener" className="text-[13px] text-accent-700 hover:underline dark:text-accent-400">
                {r.url}
              </a>
            )}
          </li>
        ))}
      </ul>
      {editing && (
        <RunbookDialog
          wsId={wsId}
          runbook={editing === 'new' ? null : editing}
          deploymentId={deploymentId}
          onClose={() => setEditing(null)}
          onDone={() => {
            setEditing(null);
            refresh();
          }}
        />
      )}
      <ConfirmDialog
        open={removing !== null}
        title={t('fleet.runbooks.removeTitle')}
        body={t('fleet.runbooks.removeBody', { title: removing?.title ?? '' })}
        confirmLabel={t('fleet.runbooks.removeConfirm')}
        pending={remove.isPending}
        error={remove.error ? errorMessage(remove.error) : undefined}
        onConfirm={() => removing && remove.mutate(removing.id)}
        onClose={() => setRemoving(null)}
      />
    </section>
  );
}

function matchKind(match: string): 'slo_breach' | 'any' | 'monitor' {
  if (match === 'slo_breach') return 'slo_breach';
  if (match === '*' || match === 'monitor:*') return 'any';
  return 'monitor';
}

function RunbookDialog({
  wsId,
  runbook,
  deploymentId,
  onClose,
  onDone,
}: {
  wsId: string;
  runbook: Runbook | null;
  deploymentId?: string;
  onClose: () => void;
  onDone: () => void;
}) {
  const { t } = useTranslation('deploy');
  const [title, setTitle] = useState(runbook?.title ?? '');
  const [match, setMatch] = useState(runbook?.match ?? 'slo_breach');
  const [steps, setSteps] = useState((runbook?.steps ?? []).join('\n'));
  const [url, setUrl] = useState(runbook?.url ?? '');
  const [owner, setOwner] = useState(runbook?.owner ?? '');
  const body: RunbookBody = {
    title: title.trim(),
    match: match.trim(),
    steps: steps
      .split('\n')
      .map((s) => s.trim())
      .filter(Boolean),
    url: url.trim() || null,
    owner: owner.trim() || null,
    ...(runbook ? {} : { deployment_id: deploymentId ?? null }),
  };
  const save = useMutation({
    mutationFn: () => (runbook ? fleetApi.updateRunbook(runbook.id, body) : fleetApi.createRunbook(wsId, body)),
    onSuccess: onDone,
  });
  return (
    <Dialog
      open
      onClose={onClose}
      title={runbook ? t('fleet.runbooks.editTitle') : t('fleet.runbooks.addTitle')}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            {t('fleet.dialog.cancel')}
          </Button>
          <Button variant="primary" disabled={!body.title || save.isPending} onClick={() => save.mutate()}>
            {t('fleet.runbooks.save')}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <div>
          <HelpLabel htmlFor="rb-title" help="deploy.runbook">
            {t('fleet.runbooks.fieldTitle')}
          </HelpLabel>
          <input id="rb-title" className={INPUT} maxLength={160} value={title} onChange={(e) => setTitle(e.target.value)} />
        </div>
        <div>
          <HelpLabel htmlFor="rb-match" help="deploy.runbookMatch">
            {t('fleet.runbooks.fieldMatch')}
          </HelpLabel>
          <input
            id="rb-match"
            className={INPUT}
            list="rb-match-list"
            maxLength={80}
            value={match}
            onChange={(e) => setMatch(e.target.value)}
          />
          <datalist id="rb-match-list">
            {MATCHES.map((m) => (
              <option key={m} value={m} />
            ))}
          </datalist>
        </div>
        <div>
          <HelpLabel htmlFor="rb-steps" help="deploy.runbookSteps">
            {t('fleet.runbooks.fieldSteps')}
          </HelpLabel>
          <textarea id="rb-steps" className={INPUT} rows={5} value={steps} onChange={(e) => setSteps(e.target.value)} />
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <HelpLabel htmlFor="rb-url" help="deploy.runbookLink">
              {t('fleet.runbooks.fieldUrl')}
            </HelpLabel>
            <input id="rb-url" type="url" className={INPUT} maxLength={500} value={url} onChange={(e) => setUrl(e.target.value)} />
          </div>
          <div>
            <HelpLabel htmlFor="rb-owner" help="deploy.runbookOwner">
              {t('fleet.runbooks.fieldOwner')}
            </HelpLabel>
            <input id="rb-owner" className={INPUT} maxLength={160} value={owner} onChange={(e) => setOwner(e.target.value)} />
          </div>
        </div>
        {save.error && <PlanLimitNotice error={save.error} workspaceId={wsId} />}
      </div>
    </Dialog>
  );
}
