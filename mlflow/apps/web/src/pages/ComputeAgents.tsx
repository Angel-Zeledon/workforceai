/**
 * Workspace settings > Compute: machines of the workspace that train for it.
 *
 * Add an agent (a name), copy the one Docker line it shows once, and the machine
 * connects out to mymlflow: nothing has to be opened on its network. The list shows
 * whether each agent is online and what hardware it reported. Revoke removes it;
 * "New token" replaces its token (the old one stops working at once).
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { Check, Copy, Cpu, KeyRound, Trash2 } from 'lucide-react';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Server } from 'lucide-react';
import { EmptyState } from '@/components/ui/EmptyState';
import { computeAgentsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { ComputeAgent, ComputeAgentCreated } from '@/api/types';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { PlanLimitNotice } from '@/components/PlanLimitNotice';
import { CodeBox } from '@/components/ui/CodeBox';
import { WithHelp } from '@/components/ui/HelpTip';
import { formatDate } from '@/i18n/format';
import { hardwareLine, type T } from '@/components/computeAgents.helpers';
import { ErrorBanner } from '@/components/ui/ErrorBanner';
import { copyText } from '@/lib/copyText';

/** Kinds of work an agent can advertise that this build has a label for. */
const KNOWN_CAPABILITIES = ['trial', 'custom_train', 'pkg_serve', 'pkg_batch'] as const;

const DOT: Record<string, string> = {
  online: 'bg-success-500',
  offline: 'bg-ink-400',
  revoked: 'bg-danger-500',
};

export function AgentStatus({ status }: { status: ComputeAgent['status'] }) {
  const { t } = useTranslation('settings');
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-ink-700 dark:text-ink-300">
      <span className={`h-2 w-2 rounded-full ${DOT[status] ?? DOT.offline}`} aria-hidden />
      {t(`compute.status.${status}`)}
    </span>
  );
}

export function ComputeAgents() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const agents = useQuery({
    queryKey: ['compute-agents', wsId],
    queryFn: () => computeAgentsApi.list(wsId),
    enabled: !!wsId,
    // Status changes while the machine starts up: look again every few seconds.
    refetchInterval: 10_000,
  });
  const [name, setName] = useState('');
  const [fresh, setFresh] = useState<ComputeAgentCreated | null>(null);
  const [copied, setCopied] = useState(false);
  const [os, setOs] = useState<'unix' | 'windows'>('unix');
  const [revokeTarget, setRevokeTarget] = useState<ComputeAgent | null>(null);
  const [rotateTarget, setRotateTarget] = useState<ComputeAgent | null>(null);

  const onToken = (a: ComputeAgentCreated) => {
    setFresh(a);
    setCopied(false);
    qc.invalidateQueries({ queryKey: ['compute-agents', wsId] });
  };
  const create = useMutation({
    mutationFn: () => computeAgentsApi.create(wsId, name.trim()),
    onSuccess: (a) => {
      setName('');
      onToken(a);
    },
  });
  const rotate = useMutation({
    mutationFn: (id: string) => computeAgentsApi.rotate(wsId, id),
    onSuccess: (a) => {
      setRotateTarget(null);
      onToken(a);
    },
  });
  const revoke = useMutation({
    mutationFn: (id: string) => computeAgentsApi.revoke(wsId, id),
    onSuccess: () => {
      setRevokeTarget(null);
      qc.invalidateQueries({ queryKey: ['compute-agents', wsId] });
    },
  });

  const rows = agents.data ?? [];
  return (
    <div className="space-y-5" data-testid="compute-agents">
      <div>
        <h2 className="text-base font-semibold text-ink-900 dark:text-ink-50">
          <WithHelp id="workspace.computeAgent">{t('compute.title')}</WithHelp>
        </h2>
        <p className="hint mt-1 max-w-2xl">{t('compute.subtitle')}</p>
      </div>

      {fresh && (
        <div className="card space-y-3 border-accent-500/50" role="status">
          <h3 className="flex items-center gap-1.5 text-sm font-medium text-accent-700 dark:text-accent-400">
            <Check size={14} aria-hidden />
            {t('compute.createdTitle', { name: fresh.name })}
          </h3>
          <p className="hint">{t('compute.createdBody')}</p>
          <div role="group" aria-label={t('compute.osLabel')} className="flex gap-2">
            {(['unix', 'windows'] as const).map((k) => (
              <button
                key={k}
                type="button"
                aria-pressed={os === k}
                className={os === k ? 'btn-secondary' : 'btn-ghost'}
                onClick={() => setOs(k)}
              >
                {t(`compute.os.${k}`)}
              </button>
            ))}
          </div>
          <CodeBox raw>{os === 'windows' ? fresh.command_windows : fresh.command}</CodeBox>
          <p className="hint">{t('compute.fileNote')}</p>
          <p className="hint">{t('compute.gpuHint')}</p>
          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              className="btn-secondary"
              onClick={() => {
                void copyText(os === 'windows' ? fresh.command_windows : fresh.command).then(setCopied);
                window.setTimeout(() => setCopied(false), 2000);
              }}
            >
              {copied ? <Check size={14} aria-hidden /> : <Copy size={14} aria-hidden />}
              {copied ? t('actions.copied', { ns: 'common' }) : t('compute.copyCommand')}
            </button>
            <button type="button" className="btn-primary" onClick={() => setFresh(null)}>
              {t('compute.savedIt')}
            </button>
          </div>
        </div>
      )}

      <form
        className="card flex flex-col gap-3 sm:flex-row sm:items-end"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim() && !create.isPending) create.mutate();
        }}
      >
        <div className="min-w-0 flex-1">
          <HelpLabel htmlFor="agent-name" help="workspace.computeAgent">
            {t('compute.nameLabel')}
          </HelpLabel>
          <input
            id="agent-name"
            className="input"
            value={name}
            maxLength={128}
            onChange={(e) => setName(e.target.value)}
            placeholder={t('compute.namePlaceholder')}
          />
        </div>
        <button type="submit" className="btn-primary" disabled={create.isPending || !name.trim()}>
          {create.isPending ? t('compute.adding') : t('compute.add')}
        </button>
      </form>
      {create.error && (
        <PlanLimitNotice error={create.error} workspaceId={wsId} fallback={errorMessage(create.error)} />
      )}

      <section aria-label={t('compute.listLabel')}>
        {agents.isLoading && <p className="hint">{t('states.loading', { ns: 'common' })}</p>}
        {agents.error && <ErrorBanner error={agents.error} />}
        {agents.data && rows.length === 0 && (
          <EmptyState icon={Server} title={t('compute.emptyTitle')} description={t('compute.empty')} />
        )}
        <ul className="space-y-3">
          {rows.map((a) => (
            <li key={a.id} className="card flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="min-w-0 space-y-1">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <span className="flex items-center gap-1.5 font-medium text-ink-900 dark:text-ink-50">
                    <Cpu size={14} aria-hidden className="text-ink-500" />
                    {a.name}
                  </span>
                  <AgentStatus status={a.status} />
                  {a.active_jobs > 0 && a.status !== 'revoked' && (
                    <span className="pill-accent">{t('compute.busy', { count: a.active_jobs })}</span>
                  )}
                </div>
                <p className="text-xs text-ink-600 dark:text-ink-300">
                  {a.status === 'revoked'
                    ? t('compute.revokedOn', { date: formatDate(a.revoked_at ?? a.created_at, 'date') })
                    : hardwareLine(a, t as unknown as T)}
                </p>
                {a.status !== 'revoked' && ((a.capabilities ?? []).length > 0 || a.advertise_addr) ? (
                  <div className="flex flex-wrap items-center gap-1.5 text-xs text-ink-600 dark:text-ink-300">
                    {(a.capabilities ?? []).length > 0 ? (
                      <>
                        <WithHelp id="training.capabilities">{t('compute.capabilities')}</WithHelp>
                        {(a.capabilities ?? []).map((c) =>
                          (KNOWN_CAPABILITIES as readonly string[]).includes(c) ? (
                            <span key={c} className="pill-neutral">
                              {t(`compute.capability.${c as (typeof KNOWN_CAPABILITIES)[number]}`)}
                            </span>
                          ) : (
                            <span key={c} className="pill-neutral font-mono" data-i18n-ignore>
                              {c}
                            </span>
                          ),
                        )}
                      </>
                    ) : null}
                    {a.advertise_addr ? (
                      <WithHelp id="training.advertiseAddr">
                        <span>{t('compute.advertiseAddr', { addr: a.advertise_addr })}</span>
                      </WithHelp>
                    ) : null}
                  </div>
                ) : null}
                <p className="text-xs text-ink-500">
                  <span className="font-mono">{a.token_prefix}…</span>
                  {' · '}
                  {a.last_seen_at
                    ? t('compute.lastSeen', { date: formatDate(a.last_seen_at, 'datetime') })
                    : t('compute.neverSeen')}
                  {a.version ? ` · v${a.version}` : ''}
                </p>
              </div>
              {a.status !== 'revoked' && (
                <div className="flex shrink-0 items-center gap-2">
                  <button
                    type="button"
                    className="btn-ghost text-xs"
                    onClick={() => {
                      rotate.reset();
                      setRotateTarget(a);
                    }}
                  >
                    <KeyRound size={13} aria-hidden /> {t('compute.rotate')}
                  </button>
                  <button
                    type="button"
                    className="btn-ghost text-xs"
                    onClick={() => {
                      revoke.reset();
                      setRevokeTarget(a);
                    }}
                  >
                    <Trash2 size={13} aria-hidden /> {t('compute.revoke')}
                  </button>
                </div>
              )}
            </li>
          ))}
        </ul>
      </section>

      <ConfirmDialog
        open={!!rotateTarget}
        title={t('compute.rotateTitle')}
        body={t('compute.rotateConfirm', { name: rotateTarget?.name ?? '' })}
        confirmLabel={t('compute.rotate')}
        pending={rotate.isPending}
        error={rotate.error ? errorMessage(rotate.error) : undefined}
        onConfirm={() => rotateTarget && rotate.mutate(rotateTarget.id)}
        onClose={() => setRotateTarget(null)}
      />
      <ConfirmDialog
        open={!!revokeTarget}
        title={t('compute.revokeTitle')}
        body={t('compute.revokeConfirm', { name: revokeTarget?.name ?? '' })}
        confirmLabel={t('compute.revoke')}
        pending={revoke.isPending}
        error={revoke.error ? errorMessage(revoke.error) : undefined}
        onConfirm={() => revokeTarget && revoke.mutate(revokeTarget.id)}
        onClose={() => setRevokeTarget(null)}
      />
    </div>
  );
}
