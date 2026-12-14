/**
 * Publish: serve a pinned version under an alias (OpenAI-compatible API, hosted chat page, MCP).
 * Moving a publication to another version passes its regression gate when it has one.
 */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Plus } from 'lucide-react';
import {
  agentShipApi,
  type AgentPublication,
  type AgentVersion,
  type EvalSet,
  type GateResult,
  type PublicationBody,
} from '@/api/agentrt';
import { Dialog } from '@/components/Dialog';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { CopyButton, ErrorLine, Field, OnceSecret, Pre } from './shipCommon';
import { errorCode, errorParams, iframeSnippet, inputCls, monoCls, pythonSnippet, useShipT } from './shipHelpers';
import { useConfirmAction } from '@/components/useConfirmAction';

const fmtScore = (v: number | null | undefined) => (v == null ? '—' : v.toFixed(3));

/** A gate verdict in words: passed or why not, with the scores. */
export function GateView({ gate }: { gate: Partial<GateResult> & { reason?: string | null } }) {
  const tt = useShipT();
  const passed = !!gate.passed;
  return (
    <div
      role="status"
      className={`rounded-md border p-2 text-[12.5px] ${
        passed ? 'border-emerald-300 dark:border-emerald-500/40' : 'border-rose-300 dark:border-rose-500/40'
      }`}
    >
      <p className="flex items-center gap-1 font-medium">
        {passed ? tt('publish.gate.passed') : tt('publish.gate.failed')} <HelpTip id="workspace.agentShipGate" />
      </p>
      {gate.reason ? <p>{tt(`publish.gate.reason.${gate.reason}`, { defaultValue: gate.reason })}</p> : null}
      <p className="hint">
        {tt('publish.gate.scores', {
          score: fmtScore(gate.score),
          threshold: fmtScore(gate.threshold),
          previous: fmtScore(gate.previous_score),
        })}
      </p>
    </div>
  );
}

function OriginsField({ id, value, onChange }: { id: string; value: string; onChange: (v: string) => void }) {
  const tt = useShipT();
  return (
    <Field label={tt('publish.origins')} htmlFor={id} help="workspace.agentShipOrigins" hint={tt('publish.originsHint')}>
      <textarea id={id} className={`${monoCls} min-h-[3rem]`} value={value} onChange={(e) => onChange(e.target.value)} />
    </Field>
  );
}

const originsList = (text: string) => text.split('\n').map((s) => s.trim()).filter(Boolean);

function CreateDialog({
  wsId,
  agentId,
  versions,
  sets,
  latest,
  open,
  onClose,
  onCreated,
}: {
  wsId: string;
  agentId: string;
  versions: AgentVersion[];
  sets: EvalSet[];
  latest: number;
  open: boolean;
  onClose: () => void;
  onCreated: (p: AgentPublication) => void;
}) {
  const tt = useShipT();
  const [alias, setAlias] = useState('');
  const [version, setVersion] = useState<number>(latest);
  const [chatPage, setChatPage] = useState(false);
  const [mcp, setMcp] = useState(false);
  const [origins, setOrigins] = useState('');
  const [cap, setCap] = useState('');
  const [gateSet, setGateSet] = useState('');
  const [gateMin, setGateMin] = useState('');
  const create = useMutation({
    mutationFn: () => {
      const body: PublicationBody = {
        alias: alias.trim().toLowerCase(),
        version,
        chat_page: chatPage,
        mcp,
        allowed_origins: originsList(origins),
        public_daily_cap: cap.trim() ? Math.trunc(Number(cap)) : null,
        gate_eval_set_id: gateSet || null,
        gate_min_score: gateMin.trim() ? Number(gateMin) : null,
      };
      return agentShipApi.createPublication(wsId, agentId, body);
    },
    onSuccess: (p) => {
      onCreated(p);
      onClose();
    },
  });
  const gateFail = errorCode(create.error) === 'agent_gate_failed' ? errorParams(create.error) : null;
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={tt('publish.new')}
      size="lg"
      footer={
        <button type="button" className="btn-primary" disabled={!alias.trim() || create.isPending} onClick={() => create.mutate()}>
          {create.isPending ? tt('common.saving') : tt('publish.create')}
        </button>
      }
    >
      <div className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={tt('publish.alias')} htmlFor="pub-alias" help="workspace.agentShipAlias" hint={tt('publish.aliasHint')}>
            <input id="pub-alias" className={monoCls} maxLength={80} value={alias} onChange={(e) => setAlias(e.target.value)} />
          </Field>
          <Field label={tt('publish.version')} htmlFor="pub-version" help="workspace.agentVersion">
            <select id="pub-version" className={inputCls} value={version} onChange={(e) => setVersion(Number(e.target.value))}>
              {versions.map((v) => (
                <option key={v.version} value={v.version}>
                  {tt('common.versionN', { version: v.version })}
                </option>
              ))}
            </select>
          </Field>
        </div>
        <div className="flex flex-wrap gap-5 text-[13px]">
          <div className="flex items-center gap-1.5">
            <input id="pub-chat" type="checkbox" checked={chatPage} onChange={(e) => setChatPage(e.target.checked)} />
            <label htmlFor="pub-chat">{tt('publish.chatPage')}</label>
            <HelpTip id="workspace.agentShipChatPage" />
          </div>
          <div className="flex items-center gap-1.5">
            <input id="pub-mcp" type="checkbox" checked={mcp} onChange={(e) => setMcp(e.target.checked)} />
            <label htmlFor="pub-mcp">{tt('publish.mcp')}</label>
            <HelpTip id="workspace.agentShipMcp" />
          </div>
        </div>
        {chatPage ? (
          <div className="grid gap-3 sm:grid-cols-2">
            <OriginsField id="pub-origins" value={origins} onChange={setOrigins} />
            <Field label={tt('publish.cap')} htmlFor="pub-cap" help="workspace.agentShipDailyCap" hint={tt('publish.capHint')}>
              <input id="pub-cap" type="number" min={0} className={inputCls} value={cap} onChange={(e) => setCap(e.target.value)} />
            </Field>
          </div>
        ) : null}
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={tt('publish.gateSet')} htmlFor="pub-gate" help="workspace.agentShipGate">
            <select id="pub-gate" className={inputCls} value={gateSet} onChange={(e) => setGateSet(e.target.value)}>
              <option value="">{tt('publish.noGate')}</option>
              {sets.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          </Field>
          {gateSet ? (
            <Field label={tt('publish.gateMin')} htmlFor="pub-gate-min" help="workspace.agentShipGateMin" hint={tt('publish.gateMinHint')}>
              <input
                id="pub-gate-min"
                type="number"
                min={0}
                max={1}
                step={0.05}
                className={inputCls}
                value={gateMin}
                onChange={(e) => setGateMin(e.target.value)}
              />
            </Field>
          ) : null}
        </div>
        {gateFail ? <GateView gate={{ ...gateFail, passed: false } as unknown as Partial<GateResult>} /> : null}
        <ErrorLine error={create.error} />
      </div>
    </Dialog>
  );
}

function PublicationCard({
  wsId,
  pub,
  versions,
  canWrite,
  onToken,
}: {
  wsId: string;
  pub: AgentPublication;
  versions: AgentVersion[];
  canWrite: boolean;
  onToken: (p: AgentPublication) => void;
}) {
  const { ask, dialog } = useConfirmAction();
  const tt = useShipT();
  const qc = useQueryClient();
  const origin = typeof window !== 'undefined' ? window.location.origin : '';
  const [target, setTarget] = useState<number>(pub.version);
  const [preview, setPreview] = useState<GateResult | null>(null);
  const [origins, setOrigins] = useState(pub.allowed_origins.join('\n'));
  const refresh = () => qc.invalidateQueries({ queryKey: ['agent-publications', wsId, pub.agent_id] });
  const check = useMutation({
    mutationFn: () => agentShipApi.gate(wsId, pub.id, target),
    onSuccess: setPreview,
  });
  const patch = useMutation({
    mutationFn: (body: PublicationBody) => agentShipApi.patchPublication(wsId, pub.id, body),
    onSuccess: (p) => {
      if (p.embed_token) onToken(p);
      setPreview(null);
      refresh();
    },
  });
  const token = useMutation({
    mutationFn: () => agentShipApi.newEmbedToken(wsId, pub.id),
    onSuccess: (p) => {
      onToken(p);
      refresh();
    },
  });
  const remove = useMutation({ mutationFn: () => agentShipApi.deletePublication(wsId, pub.id), onSuccess: refresh });
  const gateFail = errorCode(patch.error) === 'agent_gate_failed' ? errorParams(patch.error) : null;
  const baseUrl = `${origin}${pub.openai_base_url}`;
  const snippet = pythonSnippet(baseUrl, pub.alias, wsId);
  return (
    <>
      {dialog}
    <li className="space-y-3 rounded-md border border-ink-200 p-3 text-[13px] dark:border-ink-700">
      <div className="flex flex-wrap items-center gap-2">
        <code className="text-sm font-semibold">{pub.alias}</code>
        <span className="pill-neutral">{tt('common.versionN', { version: pub.version })}</span>
        <span className={pub.enabled ? 'pill-success' : 'pill-neutral'}>{pub.enabled ? tt('publish.enabled') : tt('publish.disabled')}</span>
        {pub.chat_page ? <span className="pill-accent">{tt('publish.chatPage')}</span> : null}
        {pub.mcp ? <span className="pill-accent">{tt('publish.mcp')}</span> : null}
        <span className="hint ml-auto">{formatDateTime(pub.updated_at)}</span>
      </div>

      <div className="space-y-1">
        <p className="flex items-center gap-1 font-medium">
          {tt('publish.openaiTitle')} <HelpTip id="workspace.agentShipOpenai" />
        </p>
        <p className="hint">{tt('publish.openaiIntro', { model: pub.openai_model })}</p>
        <div className="flex flex-wrap items-center gap-2">
          <code data-i18n-ignore className="break-all rounded bg-ink-50 px-1.5 py-0.5 text-[12px] dark:bg-ink-950">
            {baseUrl}
          </code>
          <CopyButton value={baseUrl} label={tt('common.copy')} />
        </div>
        <p className="hint">{tt('publish.scopeNote')}</p>
        <Pre>{snippet}</Pre>
        <CopyButton value={snippet} label={tt('publish.copySnippet')} />
      </div>

      {pub.mcp ? (
        <p className="flex items-start gap-1 hint">
          {tt('publish.mcpNote', { alias: pub.alias })} <HelpTip id="workspace.agentShipMcp" />
        </p>
      ) : null}

      {pub.chat_page ? (
        <div className="space-y-1">
          <p className="flex items-center gap-1 font-medium">
            {tt('publish.chatTitle')} <HelpTip id="workspace.agentShipChatPage" />
          </p>
          <p className="hint">
            {pub.has_embed_token ? tt('publish.tokenActive', { prefix: pub.embed_prefix ?? '' }) : tt('publish.tokenNone')}
          </p>
          <p className="hint">
            {tt('publish.capNow', {
              cap: pub.public_daily_cap == null ? tt('publish.capDefault') : formatInteger(pub.public_daily_cap),
            })}
          </p>
          {canWrite ? (
            <div className="space-y-2">
              <button type="button" className="btn-secondary" disabled={token.isPending} onClick={() => token.mutate()}>
                {tt('publish.newToken')}
              </button>
              <div className="max-w-md">
                <OriginsField id={`pub-origins-${pub.id}`} value={origins} onChange={setOrigins} />
              </div>
              <button
                type="button"
                className="btn-ghost"
                onClick={() => patch.mutate({ allowed_origins: originsList(origins) })}
              >
                {tt('publish.saveOrigins')}
              </button>
            </div>
          ) : null}
        </div>
      ) : null}

      {canWrite ? (
        <div className="space-y-2 border-t border-ink-100 pt-2 dark:border-ink-800">
          <div className="flex flex-wrap items-end gap-2">
            <div className="w-40">
              <Field label={tt('publish.moveTo')} htmlFor={`pub-move-${pub.id}`} help="workspace.agentShipMoveVersion">
                <select
                  id={`pub-move-${pub.id}`}
                  className={inputCls}
                  value={target}
                  onChange={(e) => {
                    setTarget(Number(e.target.value));
                    setPreview(null);
                  }}
                >
                  {versions.map((v) => (
                    <option key={v.version} value={v.version}>
                      {tt('common.versionN', { version: v.version })}
                    </option>
                  ))}
                </select>
              </Field>
            </div>
            <button type="button" className="btn-secondary" disabled={check.isPending} onClick={() => check.mutate()}>
              {tt('publish.checkGate')}
            </button>
            <button
              type="button"
              className="btn-primary"
              disabled={patch.isPending || target === pub.version}
              onClick={() => patch.mutate({ version: target })}
            >
              {tt('publish.move')}
            </button>
          </div>
          {preview ? <GateView gate={preview} /> : null}
          {gateFail ? <GateView gate={{ ...gateFail, passed: false } as unknown as Partial<GateResult>} /> : null}
          {!preview && !gateFail && pub.last_gate ? (
            <div>
              <p className="hint text-[12px]">{tt('publish.lastGate')}</p>
              <GateView gate={pub.last_gate} />
            </div>
          ) : null}
          <div className="flex flex-wrap gap-2">
            <button type="button" className="btn-ghost" onClick={() => patch.mutate({ enabled: !pub.enabled })}>
              {pub.enabled ? tt('publish.disable') : tt('publish.enable')}
            </button>
            <button type="button" className="btn-ghost" onClick={() => patch.mutate({ chat_page: !pub.chat_page })}>
              {pub.chat_page ? tt('publish.chatOff') : tt('publish.chatOn')}
            </button>
            <button type="button" className="btn-ghost" onClick={() => patch.mutate({ mcp: !pub.mcp })}>
              {pub.mcp ? tt('publish.mcpOff') : tt('publish.mcpOn')}
            </button>
            <button
              type="button"
              className="btn-ghost text-red-600 dark:text-red-400"
              onClick={() => {
                ask({ kind: 'remove', name: pub.alias, confirmLabel: tt('publish.unpublish'), body: tt('publish.confirmDelete', { alias: pub.alias }), onConfirm: () => remove.mutate() });
              }}
            >
              {tt('publish.unpublish')}
            </button>
          </div>
        </div>
      ) : null}
      <ErrorLine error={patch.error ?? check.error ?? token.error ?? remove.error} />
    </li>
    </>
  );
}

export function PublishTab({
  wsId,
  agentId,
  latest,
  versions,
  canWrite,
}: {
  wsId: string;
  agentId: string;
  latest: number;
  versions: AgentVersion[];
  canWrite: boolean;
}) {
  const tt = useShipT();
  const qc = useQueryClient();
  const origin = typeof window !== 'undefined' ? window.location.origin : '';
  const [creating, setCreating] = useState(false);
  const [token, setToken] = useState<{ alias: string; value: string } | null>(null);
  const pubs = useQuery({
    queryKey: ['agent-publications', wsId, agentId],
    queryFn: () => agentShipApi.publications(wsId, agentId),
  });
  const sets = useQuery({ queryKey: ['agent-eval-sets', wsId, agentId], queryFn: () => agentShipApi.evalSets(wsId, agentId) });
  const showToken = (p: AgentPublication) => {
    if (p.embed_token) setToken({ alias: p.alias, value: p.embed_token });
  };
  const pageUrl = token ? `${origin}/a/${token.value}` : '';
  const rows = pubs.data ?? [];
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-1">
          <p className="hint max-w-3xl">{tt('publish.intro')}</p>
          <HelpTip id="workspace.agentShipPublish" />
        </div>
        {canWrite ? (
          <button type="button" className="btn-primary inline-flex items-center gap-1" onClick={() => setCreating(true)}>
            <Plus className="h-4 w-4" aria-hidden />
            {tt('publish.new')}
          </button>
        ) : null}
      </div>

      {token ? (
        <div className="space-y-2">
          <OnceSecret title={tt('publish.tokenTitle', { alias: token.alias })} value={token.value} onDone={() => setToken(null)} />
          <p className="flex items-center gap-1 text-[12.5px] font-medium">
            {tt('publish.pageLink')} <HelpTip id="workspace.agentShipChatPage" />
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <a href={pageUrl} target="_blank" rel="noreferrer" className="break-all text-accent-700 underline dark:text-accent-300">
              {pageUrl}
            </a>
            <CopyButton value={pageUrl} label={tt('common.copy')} />
          </div>
          <p className="text-[12.5px] font-medium">{tt('publish.iframe')}</p>
          <Pre>{iframeSnippet(pageUrl, token.alias)}</Pre>
          <CopyButton value={iframeSnippet(pageUrl, token.alias)} label={tt('common.copy')} />
        </div>
      ) : null}

      <ErrorLine error={pubs.error} />
      {!pubs.isLoading && rows.length === 0 ? <p className="hint">{tt('publish.empty')}</p> : null}
      <ul className="space-y-3">
        {rows.map((p) => (
          <PublicationCard key={p.id} wsId={wsId} pub={p} versions={versions} canWrite={canWrite} onToken={showToken} />
        ))}
      </ul>
      {creating ? (
        <CreateDialog
          wsId={wsId}
          agentId={agentId}
          versions={versions}
          sets={sets.data ?? []}
          latest={latest}
          open
          onClose={() => setCreating(false)}
          onCreated={(p) => {
            showToken(p);
            qc.invalidateQueries({ queryKey: ['agent-publications', wsId, agentId] });
          }}
        />
      ) : null}
    </div>
  );
}
