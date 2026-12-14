/** Triggers: what starts the agent by itself (schedule, inbound webhook, platform event). */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Plus } from 'lucide-react';
import {
  agentShipApi,
  type AgentTrigger,
  type AgentVersion,
  type TriggerBody,
  type TriggerConfig,
  type TriggerFireResult,
  type TriggerKind,
} from '@/api/agentrt';
import { Dialog } from '@/components/Dialog';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatDateTime } from '@/i18n/format';
import { RunTrace } from './RunTrace';
import { CopyButton, ErrorLine, Field, OnceSecret, Pre, StatusText, Th } from './shipCommon';
import { codeText, curlExample, inputCls, monoCls, parseJsonInput, rowCls, tableCls, theadCls, useShipT } from './shipHelpers';
import { useConfirmAction } from '@/components/useConfirmAction';

function TriggerDialog({
  wsId,
  agentId,
  versions,
  editing,
  open,
  onClose,
  onCreated,
}: {
  wsId: string;
  agentId: string;
  versions: AgentVersion[];
  editing: AgentTrigger | null;
  open: boolean;
  onClose: () => void;
  onCreated: (t: AgentTrigger) => void;
}) {
  const tt = useShipT();
  const qc = useQueryClient();
  const cfg: TriggerConfig = editing?.config ?? {};
  const [kind, setKind] = useState<TriggerKind>(editing?.kind ?? 'schedule');
  const [schedMode, setSchedMode] = useState<'cron' | 'interval'>(cfg.interval_seconds ? 'interval' : 'cron');
  const [cron, setCron] = useState(cfg.cron ?? '0 7 * * 1');
  const [interval, setIntervalSec] = useState(cfg.interval_seconds ?? 3600);
  const [events, setEvents] = useState<string[]>(cfg.events ?? []);
  const [onlyThis, setOnlyThis] = useState(!!cfg.agent_id);
  const [inputText, setInputText] = useState(editing?.input != null ? JSON.stringify(editing.input, null, 2) : '');
  const [version, setVersion] = useState<number | ''>(editing?.version ?? '');
  const [minInterval, setMinInterval] = useState(editing?.min_interval_seconds ?? 60);
  const [enabled, setEnabled] = useState(editing?.enabled ?? true);
  const [inputBad, setInputBad] = useState(false);
  const eventNames = useQuery({
    queryKey: ['agent-trigger-events', wsId],
    queryFn: () => agentShipApi.triggerEvents(wsId),
    enabled: open && kind === 'event',
  });
  const save = useMutation({
    mutationFn: () => {
      const parsed = parseJsonInput(inputText);
      if (parsed instanceof Error) throw parsed;
      const config =
        kind === 'schedule'
          ? schedMode === 'cron'
            ? { cron: cron.trim() }
            : { interval_seconds: interval }
          : kind === 'event'
            ? { events, ...(onlyThis ? { agent_id: agentId } : {}) }
            : {};
      const body: TriggerBody = {
        config,
        input: parsed ?? null,
        version: version === '' ? null : version,
        enabled,
        min_interval_seconds: minInterval,
      };
      return editing
        ? agentShipApi.patchTrigger(wsId, editing.id, body)
        : agentShipApi.createTrigger(wsId, agentId, { ...body, kind });
    },
    onSuccess: (t) => {
      qc.invalidateQueries({ queryKey: ['agent-triggers', wsId, agentId] });
      if (!editing) onCreated(t);
      onClose();
    },
  });
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={editing ? tt('triggers.edit') : tt('triggers.new')}
      size="lg"
      footer={
        <button
          type="button"
          className="btn-primary"
          disabled={save.isPending || (kind === 'event' && events.length === 0)}
          onClick={() => {
            setInputBad(parseJsonInput(inputText) instanceof Error);
            save.mutate();
          }}
        >
          {save.isPending ? tt('common.saving') : editing ? tt('common.save') : tt('triggers.create')}
        </button>
      }
    >
      <div className="space-y-4">
        <Field label={tt('triggers.kind')} htmlFor="trg-kind" help="workspace.agentShipTriggerKind">
          <select
            id="trg-kind"
            className={inputCls}
            value={kind}
            disabled={!!editing}
            onChange={(e) => setKind(e.target.value as TriggerKind)}
          >
            {(['schedule', 'webhook', 'event'] as const).map((k) => (
              <option key={k} value={k}>
                {tt(`triggers.kinds.${k}`)}
              </option>
            ))}
          </select>
        </Field>

        {kind === 'schedule' ? (
          <div className="space-y-2">
            <div className="flex items-center gap-3 text-[13px]" role="radiogroup" aria-label={tt('triggers.scheduleMode')}>
              <label className="flex items-center gap-1">
                <input type="radio" name="trg-sched" checked={schedMode === 'cron'} onChange={() => setSchedMode('cron')} />
                {tt('triggers.cron')}
              </label>
              <label className="flex items-center gap-1">
                <input
                  type="radio"
                  name="trg-sched"
                  checked={schedMode === 'interval'}
                  onChange={() => setSchedMode('interval')}
                />
                {tt('triggers.interval')}
              </label>
              <HelpTip id="workspace.agentShipTriggerSchedule" />
            </div>
            {schedMode === 'cron' ? (
              <Field label={tt('triggers.cron')} htmlFor="trg-cron" help="workspace.agentShipTriggerSchedule" hint={tt('triggers.cronHint')}>
                <input id="trg-cron" className={monoCls} value={cron} onChange={(e) => setCron(e.target.value)} />
              </Field>
            ) : (
              <Field label={tt('triggers.intervalSeconds')} htmlFor="trg-interval" help="workspace.agentShipTriggerSchedule">
                <input
                  id="trg-interval"
                  type="number"
                  min={60}
                  className={inputCls}
                  value={interval}
                  onChange={(e) => setIntervalSec(Math.max(60, Math.trunc(Number(e.target.value) || 60)))}
                />
              </Field>
            )}
          </div>
        ) : null}

        {kind === 'webhook' ? <p className="hint">{tt('triggers.webhookIntro')}</p> : null}

        {kind === 'event' ? (
          <div className="space-y-2">
            <fieldset>
              <legend className="flex items-center gap-1 text-[12.5px] font-medium">
                {tt('triggers.events')} <HelpTip id="workspace.agentShipTriggerEvents" />
              </legend>
              <div className="mt-1 grid max-h-56 grid-cols-[repeat(auto-fill,minmax(14rem,1fr))] gap-x-3 gap-y-1 overflow-auto">
                {(eventNames.data ?? []).map((e) => (
                  <label key={e} className="flex items-center gap-2 text-[12px]">
                    <input
                      type="checkbox"
                      checked={events.includes(e)}
                      onChange={() => setEvents((cur) => (cur.includes(e) ? cur.filter((x) => x !== e) : [...cur, e]))}
                    />
                    <code>{e}</code>
                  </label>
                ))}
              </div>
            </fieldset>
            <div className="flex items-center gap-1.5 text-[13px]">
              <input id="trg-only" type="checkbox" checked={onlyThis} onChange={(e) => setOnlyThis(e.target.checked)} />
              <label htmlFor="trg-only">{tt('triggers.onlyThisAgent')}</label>
              <HelpTip id="workspace.agentShipTriggerOnlyThis" />
            </div>
            <ErrorLine error={eventNames.error} />
          </div>
        ) : null}

        <Field label={tt('triggers.input')} htmlFor="trg-input" help="workspace.agentShipTriggerInput" hint={tt('triggers.inputHint')}>
          <textarea
            id="trg-input"
            className={`${monoCls} min-h-[4rem]`}
            spellCheck={false}
            value={inputText}
            onChange={(e) => setInputText(e.target.value)}
          />
          {inputBad ? (
            <p role="alert" className="text-[12px] text-red-600 dark:text-red-400">
              {tt('playground.jsonInvalid')}
            </p>
          ) : null}
        </Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={tt('triggers.version')} htmlFor="trg-version" help="workspace.agentShipTriggerVersion">
            <select
              id="trg-version"
              className={inputCls}
              value={version}
              onChange={(e) => setVersion(e.target.value ? Number(e.target.value) : '')}
            >
              <option value="">{tt('triggers.latestVersion')}</option>
              {versions.map((v) => (
                <option key={v.version} value={v.version}>
                  {tt('common.versionN', { version: v.version })}
                </option>
              ))}
            </select>
          </Field>
          <Field label={tt('triggers.minInterval')} htmlFor="trg-min" help="workspace.agentShipTriggerMinInterval">
            <input
              id="trg-min"
              type="number"
              min={0}
              max={86400}
              className={inputCls}
              value={minInterval}
              onChange={(e) => setMinInterval(Math.max(0, Math.min(86400, Math.trunc(Number(e.target.value) || 0))))}
            />
          </Field>
        </div>
        <div className="flex items-center gap-1.5 text-[13px]">
          <input id="trg-enabled" type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
          <label htmlFor="trg-enabled">{tt('triggers.enabled')}</label>
          <HelpTip id="workspace.agentShipTriggerEnabled" />
        </div>
        <ErrorLine error={save.error} />
      </div>
    </Dialog>
  );
}

function triggerSummary(tt: ReturnType<typeof useShipT>, t: AgentTrigger): string {
  const c: TriggerConfig = t.config ?? {};
  if (t.kind === 'schedule') {
    return c.cron ? tt('triggers.summary.cron', { cron: c.cron }) : tt('triggers.summary.interval', { seconds: c.interval_seconds ?? 0 });
  }
  if (t.kind === 'event') return (c.events ?? []).join(', ');
  return t.hook_path ?? '';
}

export function TriggersTab({
  wsId,
  agentId,
  canWrite,
  versions,
}: {
  wsId: string;
  agentId: string;
  canWrite: boolean;
  versions: AgentVersion[];
}) {
  const { ask, dialog: confirmDialog } = useConfirmAction();
  const tt = useShipT();
  const qc = useQueryClient();
  const origin = typeof window !== 'undefined' ? window.location.origin : '';
  const [dialog, setDialog] = useState<{ editing: AgentTrigger | null } | null>(null);
  const [secret, setSecret] = useState<{ trigger: AgentTrigger; value: string } | null>(null);
  const [fired, setFired] = useState<Record<string, TriggerFireResult>>({});
  const [runOpen, setRunOpen] = useState<string | null>(null);
  const list = useQuery({
    queryKey: ['agent-triggers', wsId, agentId],
    queryFn: () => agentShipApi.triggers(wsId, agentId),
  });
  const refresh = () => qc.invalidateQueries({ queryKey: ['agent-triggers', wsId, agentId] });
  const patch = useMutation({
    mutationFn: ({ id, enabled }: { id: string; enabled: boolean }) => agentShipApi.patchTrigger(wsId, id, { enabled }),
    onSuccess: refresh,
  });
  const remove = useMutation({ mutationFn: (id: string) => agentShipApi.deleteTrigger(wsId, id), onSuccess: refresh });
  const fire = useMutation({
    mutationFn: (id: string) => agentShipApi.fireTrigger(wsId, id),
    onSuccess: (res, id) => {
      setFired((cur) => ({ ...cur, [id]: res }));
      refresh();
    },
  });
  const rotate = useMutation({
    mutationFn: (id: string) => agentShipApi.rotateTriggerSecret(wsId, id),
    onSuccess: (t) => {
      if (t.secret) setSecret({ trigger: t, value: t.secret });
      refresh();
    },
  });
  const rows = list.data ?? [];
  return (
    <>
      {confirmDialog}
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-1">
          <p className="hint max-w-3xl">{tt('triggers.intro')}</p>
          <HelpTip id="workspace.agentShipTriggers" />
        </div>
        {canWrite ? (
          <button type="button" className="btn-primary inline-flex items-center gap-1" onClick={() => setDialog({ editing: null })}>
            <Plus className="h-4 w-4" aria-hidden />
            {tt('triggers.new')}
          </button>
        ) : null}
      </div>

      {secret ? (
        <div className="space-y-2">
          <OnceSecret title={tt('triggers.secretTitle')} value={secret.value} onDone={() => setSecret(null)} />
          {secret.trigger.hook_path ? (
            <div className="space-y-1">
              <p className="flex items-center gap-1 text-[12.5px] font-medium">
                {tt('triggers.curl')} <HelpTip id="workspace.agentShipTriggerWebhook" />
              </p>
              <Pre>{curlExample(origin, secret.trigger.hook_path, secret.value)}</Pre>
              <CopyButton value={curlExample(origin, secret.trigger.hook_path, secret.value)} label={tt('common.copy')} />
            </div>
          ) : null}
        </div>
      ) : null}

      <ErrorLine error={list.error ?? patch.error ?? remove.error ?? fire.error ?? rotate.error} />
      {!list.isLoading && rows.length === 0 ? <p className="hint">{tt('triggers.empty')}</p> : null}
      {rows.length > 0 ? (
        <div className="overflow-x-auto">
          <table className={tableCls}>
            <thead className={theadCls}>
              <tr>
                <Th help="workspace.agentShipTriggerKind">{tt('triggers.col.kind')}</Th>
                <Th help="workspace.agentShipTriggerConfig">{tt('triggers.col.config')}</Th>
                <Th help="workspace.agentShipTriggerVersion">{tt('triggers.col.version')}</Th>
                <Th help="workspace.agentShipTriggerEnabled">{tt('triggers.col.state')}</Th>
                <Th help="workspace.agentShipTriggerLast">{tt('triggers.col.last')}</Th>
                <Th help="workspace.agentShipTriggerActions">{tt('triggers.col.actions')}</Th>
              </tr>
            </thead>
            <tbody>
              {rows.map((t) => (
                <tr key={t.id} className={`${rowCls} align-top`}>
                  <td className="px-2 py-1.5">{tt(`triggers.kinds.${t.kind}`)}</td>
                  <td className="px-2 py-1.5 font-mono text-[11.5px]" data-i18n-ignore>
                    {triggerSummary(tt, t)}
                    {t.kind === 'webhook' && t.secret_prefix ? (
                      <span className="hint block">{tt('triggers.secretPrefix', { prefix: t.secret_prefix })}</span>
                    ) : null}
                  </td>
                  <td className="px-2 py-1.5">
                    {t.version ? tt('common.versionN', { version: t.version }) : tt('triggers.latestVersion')}
                  </td>
                  <td className="px-2 py-1.5">
                    <span className={t.enabled ? 'pill-success' : 'pill-neutral'}>
                      {t.enabled ? tt('triggers.on') : tt('triggers.paused')}
                    </span>
                  </td>
                  <td className="px-2 py-1.5">
                    {t.last_fired_at ? <span className="block">{formatDateTime(t.last_fired_at)}</span> : <span className="hint">—</span>}
                    {t.last_status ? <StatusText status={t.last_status} /> : null}
                    {t.last_error ? (
                      <span className="block text-[12px] text-red-600 dark:text-red-400">{codeText(t.last_error)}</span>
                    ) : null}
                    {t.last_run_id ? (
                      <button type="button" className="block text-accent-700 underline dark:text-accent-300" onClick={() => setRunOpen(t.last_run_id)}>
                        {tt('triggers.lastRun')}
                      </button>
                    ) : null}
                    {fired[t.id] ? (
                      <span role="status" className="hint block">
                        {tt(`triggers.fired.${fired[t.id]!.status}`, { defaultValue: fired[t.id]!.status })}
                      </span>
                    ) : null}
                  </td>
                  <td className="px-2 py-1.5">
                    {canWrite ? (
                      <div className="flex flex-wrap gap-1">
                        <button type="button" className="btn-secondary" disabled={fire.isPending} onClick={() => fire.mutate(t.id)}>
                          {tt('triggers.fire')}
                        </button>
                        <button
                          type="button"
                          className="btn-ghost"
                          onClick={() => patch.mutate({ id: t.id, enabled: !t.enabled })}
                        >
                          {t.enabled ? tt('triggers.pause') : tt('triggers.resume')}
                        </button>
                        <button type="button" className="btn-ghost" onClick={() => setDialog({ editing: t })}>
                          {tt('common.edit')}
                        </button>
                        {t.kind === 'webhook' ? (
                          <button type="button" className="btn-ghost" onClick={() => rotate.mutate(t.id)}>
                            {tt('triggers.rotate')}
                          </button>
                        ) : null}
                        <button
                          type="button"
                          className="btn-ghost text-red-600 dark:text-red-400"
                          onClick={() => {
                            ask({ kind: 'delete', body: tt('triggers.confirmDelete'), onConfirm: () => remove.mutate(t.id) });
                          }}
                        >
                          {tt('common.delete')}
                        </button>
                      </div>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      {dialog ? (
        <TriggerDialog
          key={dialog.editing?.id ?? 'new'}
          wsId={wsId}
          agentId={agentId}
          versions={versions}
          editing={dialog.editing}
          open
          onClose={() => setDialog(null)}
          onCreated={(t) => {
            if (t.secret) setSecret({ trigger: t, value: t.secret });
          }}
        />
      ) : null}
      <Dialog open={!!runOpen} onClose={() => setRunOpen(null)} title={tt('runs.detail')} size="xl">
        {runOpen ? <RunTrace key={runOpen} wsId={wsId} runId={runOpen} canWrite={canWrite} /> : null}
      </Dialog>
    </div>
    </>
  );
}
