/**
 * /workspaces/:wsId/notebook-servers — your real Jupyter server on a compute
 * agent of the workspace: pick a size, start, open (through the API proxy in a
 * new tab), stop. Idle servers shut themselves down; the evaluation caps
 * (servers, hours, jobs) are shown next to the form.
 */

import { HelpTip, WithHelp, type HelpId } from '@/components/ui/HelpTip';
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { Code2, ExternalLink, Play, Square } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { parseApiError } from '@/api/errors';
import { computeAgentsApi } from '@/api/endpoints';
import { notebookServersApi } from '@/api/notebookServers';
import type {
  NotebookServer,
  NotebookServerAccess,
  NotebookServerFlavor,
  NotebookServerSize,
  NotebookServerStatus,
  NotebookServerUsage,
} from '@/api/types';
import { AdvancedSection } from '@/components/ui/AdvancedSection';
import { Button } from '@/components/ui/Button';
import { CopyField } from '@/components/deploy/CopyField';
import { PageHeader } from '@/components/ui/PageHeader';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { formatDateTime } from '@/i18n/format';
import { useConfirmAction } from '@/components/useConfirmAction';

/** One OpenSSH public key per line; blank lines are ignored (none = SSH stays off). */
// eslint-disable-next-line react-refresh/only-export-components
export function splitKeys(text: string): string[] | undefined {
  const keys = text
    .split('\n')
    .map((l) => l.trim())
    .filter(Boolean);
  return keys.length ? keys : undefined;
}

/** How often a server that is changing state is read again. */
export const POLL_MS = 3000;
const LIVE: NotebookServerStatus[] = ['pending', 'starting', 'running', 'stopping'];
const CHANGING: NotebookServerStatus[] = ['pending', 'starting', 'stopping'];

const REASONS = [
  'plan_cpu',
  'plan_memory',
  'plan_gpu',
  'agent_cpu',
  'agent_memory',
  'agent_gpu',
] as const;

/** The sentence for an unavailable size; an unknown reason code is shown as is. */
function reasonText(t: (k: `unavailable.${(typeof REASONS)[number]}`) => string, reason: string): string {
  return (REASONS as readonly string[]).includes(reason)
    ? t(`unavailable.${reason as (typeof REASONS)[number]}`)
    : reason;
}

const TONE: Record<NotebookServerStatus, string> = {
  pending: 'pill-neutral',
  starting: 'pill-accent',
  running: 'pill-success',
  stopping: 'pill-neutral',
  stopped: 'pill-neutral',
  failed: 'pill-danger',
};

export function NotebookServers() {
  const { ask, dialog } = useConfirmAction();
  const { t } = useTranslation('nbservers');
  const { wsId = '' } = useParams<{ wsId: string }>();
  const qc = useQueryClient();

  const [size, setSize] = useState('small');
  const [flavor, setFlavor] = useState<NotebookServerFlavor>('jupyterlab');
  const [access, setAccess] = useState<NotebookServerAccess>('full');
  const [agentId, setAgentId] = useState('');
  const [idleMinutes, setIdleMinutes] = useState('60');
  const [sshKeys, setSshKeys] = useState('');

  const agents = useQuery({
    queryKey: ['compute-agents', wsId],
    queryFn: () => computeAgentsApi.list(wsId),
    enabled: !!wsId,
  });
  const sizes = useQuery({
    queryKey: ['notebook-servers', 'sizes', wsId, agentId],
    queryFn: () => notebookServersApi.sizes(wsId, agentId || null),
    enabled: !!wsId,
    retry: false,
  });
  const usage = useQuery({
    queryKey: ['notebook-servers', 'usage', wsId],
    queryFn: () => notebookServersApi.usage(wsId),
    enabled: !!wsId && sizes.isSuccess,
  });
  const servers = useQuery({
    queryKey: ['notebook-servers', 'list', wsId],
    queryFn: () => notebookServersApi.list(wsId),
    enabled: !!wsId && sizes.isSuccess,
    refetchInterval: (q) =>
      (q.state.data ?? []).some((s) => CHANGING.includes(s.status)) ? POLL_MS : false,
  });

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['notebook-servers'] });
  };

  const start = useMutation({
    mutationFn: () =>
      notebookServersApi.start(wsId, {
        size,
        flavor,
        access,
        agent_id: agentId || null,
        idle_timeout_seconds: Math.max(1, Number(idleMinutes) || 60) * 60,
        ssh_public_keys: splitKeys(sshKeys),
      }),
    onSuccess: refresh,
  });
  const stop = useMutation({
    mutationFn: (id: string) => notebookServersApi.stop(id),
    onSuccess: refresh,
  });
  const open = useMutation({
    mutationFn: (id: string) => notebookServersApi.open(id),
    onSuccess: (r) => {
      window.open(r.url, '_blank', 'noopener');
    },
  });

  const disabled = sizes.isError && parseApiError(sizes.error).code === 'notebook_servers_disabled';
  const current = (servers.data ?? []).find((s) => LIVE.includes(s.status)) ?? null;
  const startCode = start.isError ? parseApiError(start.error).code : undefined;

  if (disabled) {
    return (
      <div className="space-y-4">
        <PageHeader title={t('title')} meta={t('subtitle')} />
        <div className="card text-sm" role="note">
          <p className="font-medium">{t('disabled.title')}</p>
          <p className="mt-1 text-ink-500 dark:text-ink-400">{t('disabled.body')}</p>
        </div>
      </div>
    );
  }

  const chosen = sizes.data?.sizes.find((s) => s.name === size);

  return (
    <>
      {dialog}
    <div className="space-y-4">
      <PageHeader title={t('title')} meta={t('subtitle')} />

      {sizes.isError && (
        <RetryErrorCard
          title={t('loadFailed')}
          error={sizes.error}
          onRetry={() => void sizes.refetch()}
        />
      )}

      {usage.data && <UsageCard usage={usage.data} />}

      {current ? (
        <ServerCard
          server={current}
          opening={open.isPending}
          stopping={stop.isPending}
          onOpen={() => open.mutate(current.id)}
          onStop={() => ask({ kind: 'stop', onConfirm: () => stop.mutate(current.id) })}
        />
      ) : (
        sizes.data && (
          <section className="card space-y-4" aria-labelledby="nbs-start">
            <h2 id="nbs-start" className="text-base font-semibold">
              <WithHelp id="platform.nbServer">{t('start.title')}</WithHelp>
            </h2>
            <fieldset className="space-y-2">
              <legend className="inline-flex items-center gap-1 text-sm font-medium">
                {t('start.size')}
                <HelpTip id="platform.nbSize" />
              </legend>
              <div role="radiogroup" aria-label={t('start.size')} className="grid gap-2 sm:grid-cols-2">
                {sizes.data.sizes.map((s) => (
                  <SizeOption
                    key={s.name}
                    size={s}
                    selected={size === s.name}
                    onSelect={() => setSize(s.name)}
                  />
                ))}
              </div>
            </fieldset>

            <div className="grid gap-3 sm:grid-cols-2">
              <HelpLabel help="platform.nbEditor" label={<span className="muted small">{t('start.flavor')}</span>} className="field">
                <select
                  className="input w-full"
                  value={flavor}
                  onChange={(e) => setFlavor(e.target.value as NotebookServerFlavor)}
                >
                  {sizes.data.flavors.map((f) => (
                    <option key={f} value={f}>
                      {t(`flavors.${f}`)}
                    </option>
                  ))}
                </select>
                <span className="text-xs text-ink-500 dark:text-ink-400">{t(`flavorHelp.${flavor}`)}</span>
              </HelpLabel>
              <AdvancedSection formId="notebook-server-start" className="sm:col-span-2">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <HelpLabel help="workspace.computeAgent" label={<span className="muted small">{t('start.agent')}</span>} className="field">
                <select
                  className="input w-full"
                  value={agentId}
                  onChange={(e) => setAgentId(e.target.value)}
                >
                  <option value="">{t('start.agentAuto')}</option>
                  {(agents.data ?? [])
                    .filter((a) => a.status !== 'revoked')
                    .map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.name} ({t(`agentStatus.${a.status === 'online' ? 'online' : 'offline'}`)})
                      </option>
                    ))}
                </select>
              </HelpLabel>
              <HelpLabel help="platform.nbAccess" label={<span className="muted small">{t('start.access')}</span>} className="field">
                <select
                  className="input w-full"
                  value={access}
                  onChange={(e) => setAccess(e.target.value as NotebookServerAccess)}
                >
                  <option value="full">{t('access.full')}</option>
                  <option value="read_only">{t('access.read_only')}</option>
                </select>
                <span className="text-xs text-ink-500 dark:text-ink-400">{t(`accessHelp.${access}`)}</span>
              </HelpLabel>
              <HelpLabel help="platform.nbIdle" label={<span className="muted small">{t('start.idle')}</span>} className="field">
                <input
                  className="input w-full"
                  type="number"
                  min={1}
                  max={sizes.data.idle.max / 60}
                  value={idleMinutes}
                  onChange={(e) => setIdleMinutes(e.target.value)}
                />
                <span className="text-xs text-ink-500 dark:text-ink-400">
                  {t('start.idleHelp', {
                    min: Math.round(sizes.data.idle.min / 60),
                    max: Math.round(sizes.data.idle.max / 60),
                  })}
                </span>
              </HelpLabel>
              <label className="field sm:col-span-2">
                <span className="muted small">{t('start.sshKeys')}</span>
                <textarea
                  className="input w-full font-mono text-xs"
                  rows={2}
                  spellCheck={false}
                  placeholder={t('start.sshKeysPlaceholder')}
                  value={sshKeys}
                  onChange={(e) => setSshKeys(e.target.value)}
                />
                <span className="text-xs text-ink-500 dark:text-ink-400">{t('start.sshKeysHelp')}</span>
              </label>
              </div>
              </AdvancedSection>
            </div>

            {start.isError && (
              <div role="alert" className="space-y-1 text-sm text-danger-700 dark:text-danger-400">
                <p>{errorMessage(start.error)}</p>
                {startCode === 'notebook_no_agent' && (
                  <p>
                    <Link className="underline" to={`/workspaces/${wsId}/settings/compute`}>
                      {t('start.addAgent')}
                    </Link>
                  </p>
                )}
              </div>
            )}
            <div className="flex justify-end">
              <Button
                variant="primary"
                icon={Play}
                disabled={start.isPending || !chosen?.available}
                onClick={() => start.mutate()}
              >
                {start.isPending ? t('start.starting') : t('start.button')}
              </Button>
            </div>
          </section>
        )
      )}

      {open.isError && (
        <div role="alert" className="text-sm text-danger-700 dark:text-danger-400">
          {errorMessage(open.error)}
        </div>
      )}
      {stop.isError && (
        <div role="alert" className="text-sm text-danger-700 dark:text-danger-400">
          {errorMessage(stop.error)}
        </div>
      )}
      <p className="text-xs text-ink-500 dark:text-ink-400">{t('isolationNote')}</p>
    </div>
    </>
  );
}

function SizeOption({
  size,
  selected,
  onSelect,
}: {
  size: NotebookServerSize;
  selected: boolean;
  onSelect: () => void;
}) {
  const { t } = useTranslation('nbservers');
  return (
    <button
      type="button"
      role="radio"
      aria-checked={selected}
      disabled={!size.available}
      onClick={onSelect}
      className={`rounded-lg border p-3 text-left text-sm transition disabled:cursor-not-allowed disabled:opacity-50 ${
        selected
          ? 'border-accent-500 bg-accent-50 dark:bg-accent-500/10'
          : 'border-ink-200 dark:border-ink-700'
      }`}
    >
      <span className="block font-medium">{size.label}</span>
      <span className="block text-xs text-ink-500 dark:text-ink-400">
        {t('sizeSpec', { cpu: size.cpu, ram: Math.round(size.memory_mb / 1024), gpu: size.gpu })}
      </span>
      {!size.available && size.reason && (
        <span className="mt-1 block text-xs text-amber-700 dark:text-amber-400">
          {reasonText(t, size.reason)}
        </span>
      )}
    </button>
  );
}

function ServerCard({
  server,
  opening,
  stopping,
  onOpen,
  onStop,
}: {
  server: NotebookServer;
  opening: boolean;
  stopping: boolean;
  onOpen: () => void;
  onStop: () => void;
}) {
  const { t } = useTranslation('nbservers');
  const idleIn = server.idle_stop_in_seconds;
  return (
    <section className="card space-y-3" aria-labelledby="nbs-current">
      <div className="flex flex-wrap items-center gap-2">
        <h2 id="nbs-current" className="text-base font-semibold">
          {t('current.title')}
        </h2>
        <span className={TONE[server.status]} data-testid="server-status">
          {t(`status.${server.status}`)}
        </span>
      </div>
      <dl className="grid gap-x-6 gap-y-1 text-sm sm:grid-cols-2">
        <Row help="platform.nbSize" k={t('current.size')} v={t('sizeSpec', { cpu: server.cpu, ram: Math.round(server.memory_mb / 1024), gpu: server.gpu })} />
        <Row k={t('current.flavor')} v={t(`flavors.${server.flavor}`)} />
        <Row help="workspace.computeAgent" k={t('current.agent')} v={server.agent_name ?? '-'} />
        <Row k={t('current.access')} v={t(`access.${server.access}`)} />
        <Row k={t('current.started')} v={server.started_at ? formatDateTime(server.started_at) : '-'} />
        {idleIn != null && (
          <Row help="platform.nbIdle" k={t('current.idle')} v={t('current.idleIn', { minutes: Math.max(1, Math.ceil(idleIn / 60)) })} />
        )}
      </dl>
      {server.status === 'running' && !server.connected && (
        <p className="text-sm text-ink-500 dark:text-ink-400">{t('current.notConnected')}</p>
      )}
      {server.status === 'failed' && server.error && (
        <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
          {server.error}
        </p>
      )}
      {server.status === 'running' && <ConnectPanel server={server} />}
      <div className="flex flex-wrap justify-end gap-2">
        <Button
          variant="primary"
          icon={server.flavor === 'code-server' ? Code2 : ExternalLink}
          disabled={server.status !== 'running' || opening}
          onClick={onOpen}
        >
          {server.flavor === 'code-server' ? t('current.openVscode') : t('current.open')}
        </Button>
        <Button
          icon={Square}
          disabled={stopping || server.status === 'stopping'}
          onClick={onStop}
        >
          {t('current.stop')}
        </Button>
      </div>
    </section>
  );
}

const CONNECT_REASONS = [
  'notebook_flavor_not_code_server',
  'notebook_server_not_running',
  'notebook_ssh_not_enabled',
  'notebook_ssh_unavailable',
] as const;

/** VS Code in the browser and over SSH: what to copy, or why it is not available on this server. */
function ConnectPanel({ server }: { server: NotebookServer }) {
  const { t } = useTranslation('nbservers');
  const info = useQuery({
    queryKey: ['notebook-servers', 'connect', server.id],
    queryFn: () => notebookServersApi.connect(server.id),
    retry: false,
  });
  if (!info.data) return null;
  const { ssh, vscode } = info.data;
  const why = (code: string | null) =>
    code && (CONNECT_REASONS as readonly string[]).includes(code)
      ? t(`connect.reason.${code as (typeof CONNECT_REASONS)[number]}`)
      : code;
  return (
    <section className="space-y-3 rounded-lg border border-ink-200 p-3 text-sm dark:border-ink-700" aria-label={t('connect.title')}>
      <h3 className="font-semibold">{t('connect.title')}</h3>
      <p className="text-xs text-ink-500 dark:text-ink-400">
        {vscode.available ? t('connect.vscodeBrowser') : (why(vscode.reason_code) ?? '')}
      </p>
      {ssh.available ? (
        <div className="space-y-2">
          <p className="text-xs text-ink-500 dark:text-ink-400">{t('connect.sshIntro')}</p>
          <CopyField label={t('connect.sshCommand')} value={`mymlflow ssh ${server.id}`} />
          <CopyField label={t('connect.sshConfig')} value={ssh.ssh_config} multiline />
          <p className="text-xs text-ink-500 dark:text-ink-400">{t('connect.vscodeDesktop', { alias: ssh.host_alias })}</p>
          <a className="text-xs underline" href={ssh.vscode_remote_uri}>
            {t('connect.openDesktop')}
          </a>
        </div>
      ) : (
        <p className="text-xs text-ink-500 dark:text-ink-400">{why(ssh.reason_code) ?? ''}</p>
      )}
    </section>
  );
}

function Row({ k, v, help }: { k: string; v: string; help?: HelpId }) {
  return (
    <div className="flex gap-2">
      <dt className="inline-flex items-center gap-1 text-ink-500 dark:text-ink-400">
        {k}
        {help ? <HelpTip id={help} /> : null}
      </dt>
      <dd className="font-medium">{v}</dd>
    </div>
  );
}

function UsageCard({ usage }: { usage: NotebookServerUsage }) {
  const { t } = useTranslation('nbservers');
  return (
    <section className="card space-y-3" aria-label={t('usage.title')}>
      <h2 className="text-base font-semibold"><WithHelp id="workspace.usage">{t('usage.title')}</WithHelp></h2>
      <Bar help="platform.nbUsageServers" label={t('usage.servers')} used={usage.servers_active} cap={usage.servers_cap} unit="" />
      <Bar help="platform.nbUsageHours" label={t('usage.hours')} used={usage.hours_used} cap={usage.hours_cap} unit="h" />
      <Bar help="platform.nbUsageRuns" label={t('usage.runs')} used={usage.runs_used} cap={usage.runs_cap} unit="" />
      {(usage.servers_cap != null || usage.hours_cap != null || usage.runs_cap != null) && (
        <p className="text-xs text-ink-500 dark:text-ink-400">{t('usage.evaluationNote')}</p>
      )}
    </section>
  );
}

function Bar({ label, used, cap, unit, help }: { label: string; used: number; cap: number | null; unit: string; help: HelpId }) {
  const { t } = useTranslation('nbservers');
  const pct = cap ? Math.min(100, Math.round((used / cap) * 100)) : 0;
  const full = cap != null && used >= cap;
  return (
    <div className="text-sm">
      <div className="flex justify-between">
        <span className="inline-flex items-center gap-1">
          {label}
          <HelpTip id={help} />
        </span>
        <span data-testid={`usage-${label}`}>
          {cap == null
            ? t('usage.noLimit', { used: `${used}${unit}` })
            : t('usage.ofCap', { used: `${used}${unit}`, cap: `${cap}${unit}` })}
        </span>
      </div>
      {cap != null && (
        <div
          role="progressbar"
          aria-label={label}
          aria-valuemin={0}
          aria-valuemax={cap}
          aria-valuenow={Math.min(used, cap)}
          className="mt-1 h-1.5 overflow-hidden rounded-full bg-ink-200 dark:bg-ink-800"
        >
          <div
            className={`h-full ${full ? 'bg-danger-500' : 'bg-accent-500'}`}
            style={{ width: `${pct}%` }}
          />
        </div>
      )}
    </div>
  );
}
