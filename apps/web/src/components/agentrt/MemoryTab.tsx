/** Memory: conversation threads with their messages, and the long-term items (search, add, forget). */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { agentShipApi, type Agent } from '@/api/agentrt';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatDate, formatDateTime, formatInteger } from '@/i18n/format';
import { ErrorLine, Field, Pre, Th } from './shipCommon';
import { inputCls, prettyJson, rowCls, tableCls, theadCls, useShipT } from './shipHelpers';
import { useConfirmAction } from '@/components/useConfirmAction';
import { useConfirmAction } from '@/components/useConfirmAction';

function Threads({ wsId, agentId, canWrite }: { wsId: string; agentId: string; canWrite: boolean }) {
  const { ask, dialog } = useConfirmAction();
  const tt = useShipT();
  const qc = useQueryClient();
  const [open, setOpen] = useState<string | null>(null);
  const threads = useQuery({ queryKey: ['agent-threads', wsId, agentId], queryFn: () => agentShipApi.threads(wsId, agentId) });
  const messages = useQuery({
    queryKey: ['agent-thread-messages', wsId, open],
    queryFn: () => agentShipApi.messages(wsId, open as string),
    enabled: !!open,
  });
  const remove = useMutation({
    mutationFn: (id: string) => agentShipApi.deleteThread(wsId, id),
    onSuccess: (_d, id) => {
      if (open === id) setOpen(null);
      qc.invalidateQueries({ queryKey: ['agent-threads', wsId, agentId] });
    },
  });
  const rows = threads.data ?? [];
  return (
    <>
      {dialog}
    <section className="space-y-2">
      <h3 className="flex items-center gap-1 text-sm font-semibold">
        {tt('memory.threads')} <HelpTip id="workspace.agentShipThreads" />
      </h3>
      <ErrorLine error={threads.error ?? remove.error} />
      {!threads.isLoading && rows.length === 0 ? <p className="hint">{tt('memory.noThreads')}</p> : null}
      {rows.length > 0 ? (
        <div className="grid gap-4 lg:grid-cols-2">
          <table className={tableCls}>
            <thead className={theadCls}>
              <tr>
                <Th help="workspace.agentShipThreadKey">{tt('memory.col.key')}</Th>
                <Th help="workspace.agentShipThreadMessages" right>
                  {tt('memory.col.messages')}
                </Th>
                <Th help="workspace.agentShipColCreated">{tt('memory.col.last')}</Th>
                <th className="px-2 py-1.5" aria-label={tt('common.actions')} />
              </tr>
            </thead>
            <tbody>
              {rows.map((t) => (
                <tr key={t.id} className={`${rowCls} ${open === t.id ? 'bg-ink-50 dark:bg-ink-800' : ''}`}>
                  <td className="px-2 py-1.5">
                    <button type="button" className="text-left text-accent-700 underline dark:text-accent-300" onClick={() => setOpen(t.id)}>
                      {t.title || t.key}
                    </button>
                  </td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{formatInteger(t.messages)}</td>
                  <td className="px-2 py-1.5">{formatDateTime(t.last_message_at ?? t.created_at)}</td>
                  <td className="px-2 py-1.5 text-right">
                    {canWrite ? (
                      <button
                        type="button"
                        className="btn-ghost text-red-600 dark:text-red-400"
                        onClick={() => {
                          ask({ kind: 'delete', title: tt('memory.forget'), body: tt('memory.confirmForgetThread'), confirmLabel: tt('memory.forget'), onConfirm: () => remove.mutate(t.id) });
                        }}
                      >
                        {tt('memory.forget')}
                      </button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div>
            <ErrorLine error={messages.error} />
            {open ? (
              <ol className="space-y-2" aria-label={tt('memory.messages')}>
                {(messages.data ?? []).map((m) => (
                  <li key={m.seq} className="rounded-md border border-ink-200 p-2 text-[13px] dark:border-ink-700">
                    <p className="hint text-[11.5px]">
                      {tt(`memory.role.${m.role}`, { defaultValue: m.role })} · {formatDateTime(m.created_at)}
                    </p>
                    {typeof m.content === 'string' ? <p className="whitespace-pre-wrap">{m.content}</p> : <Pre>{prettyJson(m.content)}</Pre>}
                  </li>
                ))}
              </ol>
            ) : (
              <p className="hint">{tt('memory.pickThread')}</p>
            )}
          </div>
        </div>
      ) : null}
    </section>
    </>
  );
}

function LongTerm({ wsId, agent, canWrite }: { wsId: string; agent: Agent; canWrite: boolean }) {
  const { ask, dialog } = useConfirmAction();
  const tt = useShipT();
  const qc = useQueryClient();
  const [q, setQ] = useState('');
  const [query, setQuery] = useState('');
  const [text, setText] = useState('');
  const [days, setDays] = useState('');
  const key = ['agent-memories', wsId, agent.id, query];
  const items = useQuery({ queryKey: key, queryFn: () => agentShipApi.memories(wsId, agent.id, query) });
  const refresh = () => qc.invalidateQueries({ queryKey: ['agent-memories', wsId, agent.id] });
  const add = useMutation({
    mutationFn: () =>
      agentShipApi.addMemory(wsId, agent.id, {
        text: text.trim(),
        retention_days: days.trim() ? Math.trunc(Number(days)) : undefined,
      }),
    onSuccess: () => {
      setText('');
      setDays('');
      refresh();
    },
  });
  const remove = useMutation({ mutationFn: (id: string) => agentShipApi.deleteMemory(wsId, id), onSuccess: refresh });
  const mem = agent.spec?.memory;
  const rows = items.data ?? [];
  return (
    <>
      {dialog}
    <section className="space-y-3">
      <h3 className="flex items-center gap-1 text-sm font-semibold">
        {tt('memory.longTerm')} <HelpTip id="workspace.agentShipLongTerm" />
      </h3>
      <p className="hint max-w-3xl">
        {mem?.long_term
          ? tt('memory.retentionOn', { days: mem.retention_days ?? 90, k: mem.recall_k ?? 3 })
          : tt('memory.retentionOff')}{' '}
        {tt('memory.caps')}
      </p>
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          setQuery(q);
        }}
      >
        <div className="w-72">
          <Field label={tt('memory.search')} htmlFor="mem-q" help="workspace.agentShipMemorySearch">
            <input id="mem-q" className={inputCls} value={q} onChange={(e) => setQ(e.target.value)} />
          </Field>
        </div>
        <button type="submit" className="btn-secondary">
          {tt('memory.searchButton')}
        </button>
      </form>
      <ErrorLine error={items.error ?? remove.error} />
      {!items.isLoading && rows.length === 0 ? <p className="hint">{tt('memory.noItems')}</p> : null}
      {rows.length > 0 ? (
        <table className={tableCls}>
          <thead className={theadCls}>
            <tr>
              <Th help="workspace.agentShipMemoryText">{tt('memory.col.text')}</Th>
              <Th help="workspace.agentShipMemoryScope">{tt('memory.col.scope')}</Th>
              <Th help="workspace.agentShipColCreated">{tt('memory.col.created')}</Th>
              <Th help="workspace.agentShipRetention">{tt('memory.col.expires')}</Th>
              {query ? (
                <Th help="workspace.agentShipMemorySearch" right>
                  {tt('memory.col.score')}
                </Th>
              ) : null}
              <th className="px-2 py-1.5" aria-label={tt('common.actions')} />
            </tr>
          </thead>
          <tbody>
            {rows.map((m) => (
              <tr key={m.id} className={rowCls}>
                <td className="whitespace-pre-wrap px-2 py-1.5">{m.text}</td>
                <td className="px-2 py-1.5 font-mono text-[11.5px]" data-i18n-ignore>
                  {m.scope}
                </td>
                <td className="px-2 py-1.5">{formatDate(m.created_at)}</td>
                <td className="px-2 py-1.5">{m.expires_at ? formatDate(m.expires_at) : tt('memory.never')}</td>
                {query ? <td className="px-2 py-1.5 text-right tabular-nums">{m.score != null ? m.score.toFixed(2) : '—'}</td> : null}
                <td className="px-2 py-1.5 text-right">
                  {canWrite ? (
                    <button
                      type="button"
                      className="btn-ghost text-red-600 dark:text-red-400"
                      onClick={() => ask({ kind: 'delete', onConfirm: () => remove.mutate(m.id) })}
                    >
                      {tt('memory.forget')}
                    </button>
                  ) : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
      {canWrite ? (
        <div className="space-y-2 rounded-md border border-ink-200 p-3 dark:border-ink-700">
          <Field label={tt('memory.addText')} htmlFor="mem-text" help="workspace.agentShipMemoryText">
            <textarea
              id="mem-text"
              className={`${inputCls} min-h-[4rem]`}
              maxLength={4000}
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
          </Field>
          <div className="w-48">
            <Field label={tt('memory.addDays')} htmlFor="mem-days" help="workspace.agentShipRetention" hint={tt('memory.addDaysHint')}>
              <input
                id="mem-days"
                type="number"
                min={1}
                max={3650}
                className={inputCls}
                value={days}
                onChange={(e) => setDays(e.target.value)}
              />
            </Field>
          </div>
          <button type="button" className="btn-primary" disabled={!text.trim() || add.isPending} onClick={() => add.mutate()}>
            {tt('memory.add')}
          </button>
          <ErrorLine error={add.error} />
        </div>
      ) : null}
    </section>
    </>
  );
}

export function MemoryTab({ wsId, agent, canWrite }: { wsId: string; agent: Agent; canWrite: boolean }) {
  return (
    <div className="space-y-8">
      <Threads wsId={wsId} agentId={agent.id} canWrite={canWrite} />
      <LongTerm wsId={wsId} agent={agent} canWrite={canWrite} />
    </div>
  );
}
