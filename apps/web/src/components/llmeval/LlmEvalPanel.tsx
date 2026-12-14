/** Evaluation view of the LLMs tab: test sets, runs, and the comparison of a run. */

import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { FlaskConical, Play, Plus } from 'lucide-react';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip } from '@/components/ui/HelpTip';
import { errorMessage } from '@/api/client';
import { evalApi } from '@/api/llmEval';
import type { EvalSet } from '@/api/llmEval';
import { llmApi } from '@/api/llmEndpoints';
import { formatDateTime } from '@/i18n/format';
import { RunDialog } from './RunDialog';
import { RunView } from './RunView';
import { ACTIVE, pct, usd } from './format';

function SetEditor({ set, canWrite, onRun }: { set: EvalSet; canWrite: boolean; onRun: () => void }) {
  const { t } = useTranslation('llm');
  const qc = useQueryClient();
  const rows = useQuery({ queryKey: ['llm-eval-rows', set.id, set.updated_at], queryFn: () => evalApi.rows(set.id) });
  const [text, setText] = useState('');
  const save = useMutation({
    mutationFn: () => evalApi.putRows(set.id, { csv: text }),
    onSuccess: () => {
      setText('');
      void qc.invalidateQueries({ queryKey: ['llm-eval-sets', set.workspace_id] });
      void qc.invalidateQueries({ queryKey: ['llm-eval-rows', set.id] });
    },
  });
  return (
    <div className="card space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold" data-i18n-ignore>{set.name}</h3>
        {canWrite && (
          <button type="button" className="btn-primary" disabled={set.row_count === 0} onClick={onRun}>
            <Play className="mr-1 inline h-4 w-4" aria-hidden />
            {t('eval.sets.run')}
          </button>
        )}
      </div>
      {rows.data && rows.data.length > 0 && (
        <div className="max-h-64 overflow-auto rounded-lg border border-ink-200 dark:border-ink-800">
          <table className="w-full text-left text-xs">
            <thead className="bg-ink-50 dark:bg-ink-900">
              <tr>
                <th scope="col" className="px-3 py-2 font-medium">{t('eval.sets.colInput')}</th>
                <th scope="col" className="px-3 py-2 font-medium">{t('eval.sets.colExpected')}</th>
              </tr>
            </thead>
            <tbody>
              {rows.data.map((r) => (
                <tr key={r.id} className="border-t border-ink-100 align-top dark:border-ink-800" data-i18n-ignore>
                  <td className="whitespace-pre-wrap break-words px-3 py-1.5">{r.input}</td>
                  <td className="whitespace-pre-wrap break-words px-3 py-1.5">{r.expected}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {canWrite && (
        <div className="space-y-2">
          <div className="flex items-center gap-1">
            <label className="block text-xs font-medium" htmlFor="llm-eval-csv">{t('eval.sets.paste')}</label>
            <HelpTip id="workspace.llmTestSet" />
          </div>
          <textarea id="llm-eval-csv" className="input font-mono text-xs" rows={5} value={text} placeholder={'input,expected\n"What is 2+2?",4'} onChange={(e) => setText(e.target.value)} />
          <p className="hint">{t('eval.sets.pasteHint')}</p>
          {save.isError && <p role="alert" className="error">{errorMessage(save.error)}</p>}
          <button type="button" className="btn-secondary" disabled={!text.trim() || save.isPending} onClick={() => save.mutate()}>
            {t('eval.sets.replaceRows')}
          </button>
        </div>
      )}
    </div>
  );
}

export function LlmEvalPanel({ wsId, canWrite }: { wsId: string; canWrite: boolean }) {
  const { t } = useTranslation('llm');
  const qc = useQueryClient();
  const sets = useQuery({ queryKey: ['llm-eval-sets', wsId], queryFn: () => evalApi.sets(wsId) });
  const limits = useQuery({ queryKey: ['llm-eval-limits', wsId], queryFn: () => evalApi.limits(wsId) });
  const endpoints = useQuery({ queryKey: ['llm-endpoints', wsId], queryFn: () => llmApi.endpoints(wsId) });
  const runs = useQuery({
    queryKey: ['llm-eval-runs', wsId],
    queryFn: () => evalApi.runs(wsId),
    refetchInterval: (q) => (q.state.data?.some((r) => ACTIVE.includes(r.status)) ? 3000 : false),
  });
  const [selected, setSelected] = useState<string | null>(null);
  const [name, setName] = useState('');
  const [running, setRunning] = useState<EvalSet | null>(null);
  const [runId, setRunId] = useState<string | null>(null);
  const [removing, setRemoving] = useState<EvalSet | null>(null);
  const create = useMutation({
    mutationFn: () => evalApi.createSet(wsId, { name: name.trim() }),
    onSuccess: (s) => {
      setName('');
      setSelected(s.id);
      void qc.invalidateQueries({ queryKey: ['llm-eval-sets', wsId] });
    },
  });
  const remove = useMutation({
    mutationFn: (s: EvalSet) => evalApi.deleteSet(s.id),
    onSuccess: () => {
      setRemoving(null);
      setSelected(null);
      void qc.invalidateQueries({ queryKey: ['llm-eval-sets', wsId] });
    },
  });
  if (runId) return <RunView runId={runId} onBack={() => setRunId(null)} />;
  const list = sets.data ?? [];
  const current = list.find((s) => s.id === selected) ?? null;
  const eps = (endpoints.data ?? []).filter((e) => e.enabled);

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-base font-semibold">{t('eval.title')} <HelpTip id="workspace.llmTestSet" /></h2>
        <p className="hint max-w-3xl">{t('eval.intro')}</p>
      </div>
      {sets.isError && <p role="alert" className="error">{errorMessage(sets.error)}</p>}
      {canWrite && (
        <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); if (name.trim()) create.mutate(); }}>
          <div className="flex items-center gap-1">
            <label className="text-xs">
            {t('eval.sets.name')}
            <input className="input mt-1" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />
          </label>
            <HelpTip id="workspace.llmTestSet" />
          </div>
          <button type="submit" className="btn-primary" disabled={!name.trim() || create.isPending}>
            <Plus className="mr-1 inline h-4 w-4" aria-hidden />
            {t('eval.sets.create')}
          </button>
          {create.isError && <p role="alert" className="error">{errorMessage(create.error)}</p>}
        </form>
      )}
      {sets.data && list.length === 0 && (
        <EmptyState icon={FlaskConical} title={t('eval.sets.emptyTitle')} description={t('eval.sets.emptyBody')} />
      )}
      <ul className="space-y-2">
        {list.map((s) => (
          <li key={s.id} className="space-y-2">
            <div className="card flex flex-wrap items-center justify-between gap-2">
              <button type="button" className="min-w-0 text-left" aria-expanded={selected === s.id} onClick={() => setSelected(selected === s.id ? null : s.id)}>
                <span className="font-medium" data-i18n-ignore>{s.name}</span>
                <span className="ml-2 text-xs text-ink-500 dark:text-ink-400">{t('eval.sets.rows', { count: s.row_count })}</span>
              </button>
              {canWrite && (
                <button type="button" className="btn-ghost text-xs text-danger-700 dark:text-danger-400" onClick={() => setRemoving(s)}>
                  {t('eval.sets.delete')}
                </button>
              )}
            </div>
            {current?.id === s.id && <SetEditor set={s} canWrite={canWrite} onRun={() => setRunning(s)} />}
          </li>
        ))}
      </ul>

      <section aria-labelledby="llm-eval-runs-h" className="space-y-2">
        <h3 id="llm-eval-runs-h" className="text-sm font-semibold">{t('eval.runs.title')}</h3>
        {runs.data && runs.data.length === 0 && <p className="hint">{t('eval.runs.empty')}</p>}
        <ul className="space-y-1">
          {(runs.data ?? []).map((r) => (
            <li key={r.id}>
              <button type="button" className="card-tight flex w-full flex-wrap items-center justify-between gap-2 text-left text-sm" onClick={() => setRunId(r.id)}>
                <span><span className="font-medium" data-i18n-ignore>{r.set_name}</span> <span className="text-xs text-ink-500">{formatDateTime(r.created_at)}</span></span>
                <span className="text-xs tabular-nums text-ink-600 dark:text-ink-300">
                  {(t as unknown as (k: string) => string)(`eval.status.${r.status}`)}
                  {' - '}
                  {r.candidates.map((c) => `${c.label} ${pct(c.summary?.pass_rate)}`).join(', ')}
                  {' - '}
                  {usd(r.spent_usd)}
                </span>
              </button>
            </li>
          ))}
        </ul>
      </section>

      {running && limits.data && (
        <RunDialog
          key={running.id}
          open
          onClose={() => setRunning(null)}
          wsId={wsId}
          set={running}
          endpoints={eps}
          limits={limits.data}
          onStarted={(id) => setRunId(id)}
        />
      )}
      <ConfirmDialog
        open={!!removing}
        title={t('eval.sets.deleteTitle')}
        body={t('eval.sets.deleteBody')}
        confirmLabel={t('eval.sets.delete')}
        pending={remove.isPending}
        error={remove.error ? errorMessage(remove.error) : undefined}
        onConfirm={() => removing && remove.mutate(removing)}
        onClose={() => { setRemoving(null); remove.reset(); }}
      />
    </div>
  );
}
