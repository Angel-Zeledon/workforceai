/**
 * /workspaces/:wsId/agents            AI agents of the workspace (list, create, archive)
 * /workspaces/:wsId/agents/:agentId   one agent; tabs in `?tab=` (builder, versions, playground, runs,
 *                                     approvals, triggers, publish, memory, evals, identity, budget)
 *
 * The model only proposes; code checks every call against the version's rules and anything that
 * changes the platform waits for an approver. Roles are enforced by the API; the UI hides what a
 * viewer cannot use.
 */
import { AccessButton } from '@/components/access/AccessPanel';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Bot, Plus } from 'lucide-react';
import { agentApi, type Agent } from '@/api/agentrt';
import { Dialog } from '@/components/Dialog';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip } from '@/components/ui/HelpTip';
import { PageHeader } from '@/components/ui/PageHeader';
import { Tabs } from '@/components/ui/Tabs';
import { ApprovalsTab } from '@/components/agentrt/ApprovalsTab';
import { BudgetTab } from '@/components/agentrt/BudgetTab';
import { BuilderTab } from '@/components/agentrt/BuilderTab';
import { EvalsTab } from '@/components/agentrt/EvalsTab';
import { IdentityTab } from '@/components/agentrt/IdentityTab';
import { MemoryTab } from '@/components/agentrt/MemoryTab';
import { PlaygroundTab } from '@/components/agentrt/PlaygroundTab';
import { PublishTab } from '@/components/agentrt/PublishTab';
import { RunsTab } from '@/components/agentrt/RunsTab';
import { TriggersTab } from '@/components/agentrt/TriggersTab';
import { VersionsTab } from '@/components/agentrt/VersionsTab';
import { ErrorLine, Field, StatusText, Th } from '@/components/agentrt/shipCommon';
import { inputCls, rowCls, tableCls, theadCls, usd, useShipT } from '@/components/agentrt/shipHelpers';
import { minimalSpec } from '@/components/agentrt/specEdit';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatInteger } from '@/i18n/format';
import { useUrlTab } from '@/nav/useUrlTab';
import { PageTour } from '@/components/onboarding/PageTour';

export type AgentTab =
  | 'builder'
  | 'versions'
  | 'playground'
  | 'runs'
  | 'approvals'
  | 'triggers'
  | 'publish'
  | 'memory'
  | 'evals'
  | 'identity'
  | 'budget';

const TABS: AgentTab[] = [
  'builder',
  'versions',
  'playground',
  'runs',
  'approvals',
  'triggers',
  'publish',
  'memory',
  'evals',
  'identity',
  'budget',
];

// ------------------------------------------------------------------ create

export function NewAgentDialog({ wsId, open, onClose }: { wsId: string; open: boolean; onClose: (a?: Agent) => void }) {
  const tt = useShipT();
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [instructions, setInstructions] = useState('');
  const create = useMutation({
    mutationFn: () =>
      agentApi.create(wsId, {
        name: name.trim(),
        description: description.trim() || undefined,
        spec: minimalSpec(instructions.trim()),
      }),
    onSuccess: (a) => onClose(a),
  });
  return (
    <Dialog
      open={open}
      onClose={() => onClose()}
      title={tt('list.new')}
      size="lg"
      footer={
        <button
          type="button"
          className="btn-primary"
          disabled={!name.trim() || !instructions.trim() || create.isPending}
          onClick={() => create.mutate()}
        >
          {create.isPending ? tt('list.creating') : tt('list.create')}
        </button>
      }
    >
      <div className="space-y-4">
        <p className="hint">{tt('list.createIntro')}</p>
        <Field label={tt('list.name')} htmlFor="new-agent-name" help="workspace.agentShipName" hint={tt('list.nameHint')}>
          <input id="new-agent-name" className={inputCls} maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label={tt('builder.description')} htmlFor="new-agent-description" help="workspace.agentShipDescription">
          <input
            id="new-agent-description"
            className={inputCls}
            maxLength={2000}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </Field>
        <Field label={tt('builder.instructions')} htmlFor="new-agent-instructions" help="workspace.agentInstructions">
          <textarea
            id="new-agent-instructions"
            className={`${inputCls} min-h-[6rem]`}
            maxLength={8000}
            value={instructions}
            onChange={(e) => setInstructions(e.target.value)}
          />
        </Field>
        <ErrorLine error={create.error} />
      </div>
    </Dialog>
  );
}

// ------------------------------------------------------------------ list

function AgentList({ wsId }: { wsId: string }) {
  const tt = useShipT();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { canWrite } = useWorkspaceAccess(wsId);
  const [creating, setCreating] = useState(false);
  const [archived, setArchived] = useState(false);
  const list = useQuery({
    queryKey: ['agents', wsId, archived ? 'all' : 'active'],
    queryFn: () => (archived ? agentApi.agentsAll(wsId) : agentApi.agents(wsId)),
    enabled: !!wsId,
  });
  const patch = useMutation({
    mutationFn: ({ id, status }: { id: string; status: 'active' | 'archived' }) => agentApi.patch(wsId, id, { status }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['agents', wsId] }),
  });
  const rows = list.data ?? [];
  return (
    <div className="space-y-5">
      <PageHeader title={tt('page.title')} meta={tt('page.subtitle')} />
      <PageTour id="agents" />
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-1.5 text-[13px]">
          <input id="agents-archived" type="checkbox" checked={archived} onChange={(e) => setArchived(e.target.checked)} />
          <label htmlFor="agents-archived">{tt('list.showArchived')}</label>
          <HelpTip id="workspace.agentShipArchive" />
        </div>
        {canWrite ? (
          <button type="button" className="btn-primary inline-flex items-center gap-1" onClick={() => setCreating(true)}>
            <Plus className="h-4 w-4" aria-hidden />
            {tt('list.new')}
          </button>
        ) : null}
      </div>
      <ErrorLine error={list.error ?? patch.error} />
      {!list.isLoading && !list.isError && rows.length === 0 ? (
        <EmptyState icon={Bot} title={tt('list.empty')} description={tt('list.emptyHint')} />
      ) : null}
      {rows.length > 0 ? (
        <div className="overflow-x-auto">
          <table className={tableCls}>
            <thead className={theadCls}>
              <tr>
                <Th help="workspace.agentRuntime">{tt('list.col.name')}</Th>
                <Th help="workspace.agentShipColStatus">{tt('list.col.status')}</Th>
                <Th help="workspace.agentVersion">{tt('list.col.version')}</Th>
                <Th help="workspace.agentShipColRuns" right>
                  {tt('list.col.runs')}
                </Th>
                <Th help="workspace.agentShipMonthSpent" right>
                  {tt('list.col.month')}
                </Th>
                <Th help="workspace.agentShipMonthlyBudget" right>
                  {tt('list.col.budget')}
                </Th>
                <th className="px-2 py-1.5" aria-label={tt('common.actions')} />
              </tr>
            </thead>
            <tbody>
              {rows.map((a) => (
                <tr key={a.id} className={rowCls}>
                  <td className="px-2 py-1.5">
                    <Link to={`/workspaces/${wsId}/agents/${a.id}`} className="font-medium text-accent-700 underline dark:text-accent-300">
                      {a.name}
                    </Link>
                    {a.description ? <span className="hint block text-[12px]">{a.description}</span> : null}
                  </td>
                  <td className="px-2 py-1.5">
                    <StatusText status={a.status} />
                  </td>
                  <td className="px-2 py-1.5">{tt('common.versionN', { version: a.latest_version })}</td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{formatInteger(a.runs_total)}</td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{usd(a.month_spent_usd ?? 0)}</td>
                  <td className="px-2 py-1.5 text-right tabular-nums">
                    {a.monthly_budget_usd != null ? usd(a.monthly_budget_usd) : '—'}
                  </td>
                  <td className="px-2 py-1.5 text-right">
                    {canWrite ? (
                      <button
                        type="button"
                        className="btn-ghost"
                        disabled={patch.isPending}
                        onClick={() => patch.mutate({ id: a.id, status: a.status === 'active' ? 'archived' : 'active' })}
                      >
                        {a.status === 'active' ? tt('list.archive') : tt('list.unarchive')}
                      </button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      {creating ? (
        <NewAgentDialog
          wsId={wsId}
          open
          onClose={(a) => {
            setCreating(false);
            if (a) {
              qc.invalidateQueries({ queryKey: ['agents', wsId] });
              navigate(`/workspaces/${wsId}/agents/${a.id}`);
            }
          }}
        />
      ) : null}
    </div>
  );
}

// ------------------------------------------------------------------ detail

function AgentDetail({ wsId, agentId }: { wsId: string; agentId: string }) {
  const tt = useShipT();
  const qc = useQueryClient();
  const { canWrite, isAdmin } = useWorkspaceAccess(wsId);
  const tab = useUrlTab<AgentTab>({
    tabs: TABS.map((value) => ({ value, label: tt(`tab.${value}`) })),
    'aria-label': tt('tab.label'),
  });
  const agent = useQuery({ queryKey: ['agent', wsId, agentId], queryFn: () => agentApi.agent(wsId, agentId) });
  const catalog = useQuery({ queryKey: ['agent-catalog', wsId], queryFn: () => agentApi.catalog(wsId) });
  const versions = useQuery({ queryKey: ['agent-versions', wsId, agentId], queryFn: () => agentApi.versions(wsId, agentId) });
  const patch = useMutation({
    mutationFn: (status: 'active' | 'archived') => agentApi.patch(wsId, agentId, { status }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['agent', wsId, agentId] });
      qc.invalidateQueries({ queryKey: ['agents', wsId] });
    },
  });
  const a = agent.data;
  if (!a) {
    return (
      <div className="space-y-3">
        <Link to={`/workspaces/${wsId}/agents`} className="text-[13px] text-accent-700 underline dark:text-accent-300">
          ← {tt('page.back')}
        </Link>
        {agent.isError ? <ErrorLine error={agent.error} /> : <p className="hint">{tt('common.loading')}</p>}
      </div>
    );
  }
  const vlist = versions.data ?? [];
  const writer = canWrite && a.status === 'active';
  return (
    <div className="space-y-5">
      <PageHeader
        title={a.name}
        status={<StatusText status={a.status} />}
        meta={
          <span className="inline-flex flex-wrap items-center gap-2">
            <Link to={`/workspaces/${wsId}/agents`} className="text-accent-700 underline dark:text-accent-300">
              {tt('page.back')}
            </Link>
            <span>{tt('common.versionN', { version: a.latest_version })}</span>
            {a.description ? <span>· {a.description}</span> : null}
          </span>
        }
        tabs={<Tabs {...tab.tabsProps} />}
      />
      <div className="flex items-center gap-2">
        <AccessButton wsId={wsId} kind="agent" resourceId={a.id} />
      </div>
      {canWrite ? (
        <div className="flex items-center gap-2">
          <button
            type="button"
            className="btn-ghost"
            disabled={patch.isPending}
            onClick={() => patch.mutate(a.status === 'active' ? 'archived' : 'active')}
          >
            {a.status === 'active' ? tt('list.archive') : tt('list.unarchive')}
          </button>
          <HelpTip id="workspace.agentShipArchive" />
          <ErrorLine error={patch.error} />
        </div>
      ) : null}
      <div {...tab.panelProps}>
        {tab.value === 'builder' ? (
          <BuilderTab key={`${a.id}-${a.latest_version}`} wsId={wsId} agent={a} catalog={catalog.data} canWrite={canWrite} />
        ) : null}
        {tab.value === 'versions' ? <VersionsTab wsId={wsId} agentId={a.id} /> : null}
        {tab.value === 'playground' ? <PlaygroundTab wsId={wsId} agent={a} canWrite={canWrite} /> : null}
        {tab.value === 'runs' ? <RunsTab wsId={wsId} agentId={a.id} canWrite={canWrite} /> : null}
        {tab.value === 'approvals' ? <ApprovalsTab wsId={wsId} agentId={a.id} canWrite={canWrite} /> : null}
        {tab.value === 'triggers' ? <TriggersTab wsId={wsId} agentId={a.id} canWrite={writer} versions={vlist} /> : null}
        {tab.value === 'publish' ? (
          <PublishTab wsId={wsId} agentId={a.id} latest={a.latest_version} versions={vlist} canWrite={writer} />
        ) : null}
        {tab.value === 'memory' ? <MemoryTab wsId={wsId} agent={a} canWrite={canWrite} /> : null}
        {tab.value === 'evals' ? (
          <EvalsTab
            wsId={wsId}
            agentId={a.id}
            versions={vlist}
            latest={a.latest_version}
            catalog={catalog.data}
            canWrite={writer}
          />
        ) : null}
        {tab.value === 'identity' ? (
          <IdentityTab wsId={wsId} agentId={a.id} isAdmin={isAdmin} runsAsAgent={a.spec?.run_as === 'agent'} />
        ) : null}
        {tab.value === 'budget' ? <BudgetTab key={`${a.id}-${a.monthly_budget_usd ?? 'none'}`} wsId={wsId} agent={a} canWrite={canWrite} /> : null}
      </div>
    </div>
  );
}

export function Agents() {
  const { wsId = '', agentId } = useParams<{ wsId: string; agentId?: string }>();
  return agentId ? <AgentDetail key={agentId} wsId={wsId} agentId={agentId} /> : <AgentList wsId={wsId} />;
}
