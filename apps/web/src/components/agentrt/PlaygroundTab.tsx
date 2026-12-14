/** Playground: run the agent on a task (text or JSON), optionally in a conversation thread, and follow its steps. */
import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Play } from 'lucide-react';
import { agentApi, type Agent } from '@/api/agentrt';
import { HelpTip } from '@/components/ui/HelpTip';
import { RunTrace } from './RunTrace';
import { ErrorLine, Field } from './shipCommon';
import { inputCls, monoCls, parseJsonInput, useShipT } from './shipHelpers';

export function PlaygroundTab({ wsId, agent, canWrite }: { wsId: string; agent: Agent; canWrite: boolean }) {
  const tt = useShipT();
  const [kind, setKind] = useState<'text' | 'json'>('text');
  const [input, setInput] = useState('');
  const [thread, setThread] = useState('');
  const [version, setVersion] = useState<number | ''>('');
  const [runId, setRunId] = useState<string | null>(null);
  const [jsonError, setJsonError] = useState(false);
  const versions = useQuery({
    queryKey: ['agent-versions', wsId, agent.id],
    queryFn: () => agentApi.versions(wsId, agent.id),
  });
  const start = useMutation({
    mutationFn: (value: unknown) =>
      agentApi.startWith(wsId, agent.id, {
        input: value,
        version: version === '' ? undefined : version,
        thread: thread.trim() || undefined,
      }),
    onSuccess: (r) => setRunId(r.id),
  });
  const go = () => {
    let value: unknown = input.trim() || null;
    if (kind === 'json') {
      const parsed = parseJsonInput(input);
      if (parsed instanceof Error) {
        setJsonError(true);
        return;
      }
      value = parsed ?? null;
    }
    setJsonError(false);
    start.mutate(value);
  };
  const canRun = canWrite && agent.status === 'active';
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <div className="space-y-3">
        <p className="hint">{tt('playground.intro')}</p>
        <div className="flex items-center gap-3 text-[13px]" role="radiogroup" aria-label={tt('playground.inputKind')}>
          {(['text', 'json'] as const).map((k) => (
            <label key={k} className="flex items-center gap-1">
              <input type="radio" name="pg-kind" checked={kind === k} onChange={() => setKind(k)} />
              {tt(`playground.kind.${k}`)}
            </label>
          ))}
          <HelpTip id="workspace.agentShipPlaygroundInput" />
        </div>
        <Field label={tt('playground.input')} htmlFor="pg-input" help="workspace.agentShipPlaygroundInput">
          <textarea
            id="pg-input"
            className={`${kind === 'json' ? monoCls : inputCls} min-h-[7rem]`}
            value={input}
            spellCheck={kind === 'text'}
            onChange={(e) => setInput(e.target.value)}
          />
          {jsonError ? (
            <p role="alert" className="text-[12px] text-red-600 dark:text-red-400">
              {tt('playground.jsonInvalid')}
            </p>
          ) : null}
        </Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field
            label={tt('playground.thread')}
            htmlFor="pg-thread"
            help="workspace.agentShipThreadKey"
            hint={tt('playground.threadHint')}
          >
            <input
              id="pg-thread"
              className={inputCls}
              maxLength={100}
              value={thread}
              onChange={(e) => setThread(e.target.value)}
            />
          </Field>
          <Field label={tt('playground.version')} htmlFor="pg-version" help="workspace.agentVersion">
            <select
              id="pg-version"
              className={inputCls}
              value={version}
              onChange={(e) => setVersion(e.target.value ? Number(e.target.value) : '')}
            >
              <option value="">{tt('playground.latest', { version: agent.latest_version })}</option>
              {(versions.data ?? []).map((v) => (
                <option key={v.version} value={v.version}>
                  {tt('common.versionN', { version: v.version })}
                </option>
              ))}
            </select>
          </Field>
        </div>
        <p className="hint text-[12px]">{tt('playground.approvalNote')}</p>
        {canRun ? (
          <button type="button" className="btn-primary inline-flex items-center gap-1" disabled={start.isPending} onClick={go}>
            <Play className="h-4 w-4" aria-hidden />
            {start.isPending ? tt('playground.starting') : tt('playground.run')}
          </button>
        ) : (
          <p className="hint">{agent.status === 'active' ? tt('common.readOnly') : tt('playground.archived')}</p>
        )}
        <ErrorLine error={start.error} />
      </div>
      <div>{runId ? <RunTrace key={runId} wsId={wsId} runId={runId} canWrite={canWrite} /> : <p className="hint">{tt('playground.empty')}</p>}</div>
    </div>
  );
}
