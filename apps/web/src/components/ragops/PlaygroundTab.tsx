/** Prompt playground: one message through up to three candidates (endpoint + registry prompt), side by side. */
import { useEffect, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Link, useSearchParams } from 'react-router-dom';
import { Plus, Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { genaiApi } from '@/api/genai';
import { llmApi } from '@/api/llmEndpoints';
import { ragopsApi } from '@/api/ragops';
import type { PlaygroundCandidate, PlaygroundResult } from '@/api/ragops';
import { localizeCode } from '@/api/errors';
import { ErrorLine, Field, inputCls, useT } from './common';

interface Cand {
  label: string;
  endpoint: string;
  prompt: string;
  vars: string;
  system: string;
}
const blank = (): Cand => ({ label: '', endpoint: '', prompt: '', vars: '', system: '' });

/** `name=value` lines to an object. */
// eslint-disable-next-line react-refresh/only-export-components
export function parseVars(text: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const line of text.split('\n')) {
    const i = line.indexOf('=');
    if (i > 0) out[line.slice(0, i).trim()] = line.slice(i + 1).trim();
  }
  return out;
}

export function PlaygroundTab({ wsId, canWrite }: { wsId: string; canWrite: boolean }) {
  const tt = useT();
  const [params] = useSearchParams();
  const traceId = params.get('trace');
  const [cands, setCands] = useState<Cand[]>([blank()]);
  const [input, setInput] = useState('');
  const [maxTokens, setMaxTokens] = useState('500');
  const [temperature, setTemperature] = useState('0.2');
  const [out, setOut] = useState<PlaygroundResult | null>(null);

  const eps = useQuery({ queryKey: ['llm-endpoints', wsId], queryFn: () => llmApi.endpoints(wsId) });
  const prompts = useQuery({ queryKey: ['genai-prompts', wsId], queryFn: () => genaiApi.prompts(wsId) });
  const seed = useQuery({
    queryKey: ['ragops', 'seed', traceId],
    queryFn: () => ragopsApi.playgroundSeed(traceId as string),
    enabled: !!traceId,
  });
  useEffect(() => {
    if (seed.data) {
      setInput(seed.data.input);
      setCands([{ ...blank(), endpoint: seed.data.endpoint ?? '', prompt: seed.data.prompt ?? '' }]);
    }
  }, [seed.data]);

  const epOptions = [{ value: '', label: tt('pipeline.none') }, ...(eps.data ?? []).filter((e) => e.enabled).map((e) => ({ value: e.name, label: e.name }))];
  const patch = (i: number, p: Partial<Cand>) => setCands((xs) => xs.map((x, j) => (j === i ? { ...x, ...p } : x)));

  const run = useMutation({
    mutationFn: () => {
      const candidates: PlaygroundCandidate[] = cands.map((c, i) => ({
        label: c.label.trim() || tt('play.candidateN', { n: i + 1 }),
        endpoint: c.endpoint,
        ...(c.prompt.trim() ? { prompt: c.prompt.trim(), variables: parseVars(c.vars) } : {}),
        ...(!c.prompt.trim() && c.system.trim() ? { system: c.system.trim() } : {}),
      }));
      return ragopsApi.playground(wsId, { candidates, input, max_tokens: Number(maxTokens) || 500, temperature: temperature === '' ? null : Number(temperature) });
    },
    onSuccess: setOut,
  });
  const ready = canWrite && input.trim() && cands.every((c) => c.endpoint);

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-1.5">
        <p className="text-[13px] text-ink-600 dark:text-ink-300">{tt('play.intro')}</p>
        <HelpTip id="ragops.playground" />
      </div>
      {traceId ? <p className="text-[12.5px] text-ink-500">{tt('play.fromTrace')}</p> : null}
      <ErrorLine error={seed.error} />
      <datalist id="ragops-prompts">
        {(prompts.data ?? []).map((p) => (
          <option key={p.id} value={p.name} />
        ))}
      </datalist>
      <div className="grid gap-3 lg:grid-cols-3">
        {cands.map((c, i) => (
          <Card key={i} className="space-y-2 p-3">
            <div className="flex items-center justify-between">
              <h3 className="text-[13px] font-semibold">{tt('play.candidateN', { n: i + 1 })}</h3>
              {cands.length > 1 ? <Button variant="ghost" icon={Trash2} aria-label={tt('play.remove', { n: i + 1 })} onClick={() => setCands((xs) => xs.filter((_, j) => j !== i))} /> : null}
            </div>
            <Field label={tt('play.label')} htmlFor={`pg-l-${i}`}>
              <input id={`pg-l-${i}`} className={inputCls} value={c.label} onChange={(e) => patch(i, { label: e.target.value })} />
            </Field>
            <Field label={tt('play.endpoint')} htmlFor={`pg-e-${i}`}>
              <Select id={`pg-e-${i}`} value={c.endpoint} onChange={(v) => patch(i, { endpoint: v })} options={epOptions} />
            </Field>
            <Field label={tt('play.prompt')} htmlFor={`pg-p-${i}`} hint={tt('play.promptHint')}>
              <input id={`pg-p-${i}`} list="ragops-prompts" className={inputCls} value={c.prompt} onChange={(e) => patch(i, { prompt: e.target.value })} />
            </Field>
            {c.prompt.trim() ? (
              <Field label={tt('play.variables')} htmlFor={`pg-v-${i}`} hint={tt('play.variablesHint')}>
                <textarea id={`pg-v-${i}`} rows={3} className={`${inputCls} font-mono`} value={c.vars} onChange={(e) => patch(i, { vars: e.target.value })} />
              </Field>
            ) : (
              <Field label={tt('play.system')} htmlFor={`pg-s-${i}`}>
                <textarea id={`pg-s-${i}`} rows={3} className={inputCls} value={c.system} onChange={(e) => patch(i, { system: e.target.value })} />
              </Field>
            )}
          </Card>
        ))}
      </div>
      {cands.length < 3 ? (
        <Button icon={Plus} onClick={() => setCands((xs) => [...xs, { ...xs[xs.length - 1]!, label: '' }])}>
          {tt('play.addCandidate')}
        </Button>
      ) : null}
      <Field label={tt('play.input')} htmlFor="pg-input">
        <textarea id="pg-input" rows={4} className={inputCls} value={input} onChange={(e) => setInput(e.target.value)} />
      </Field>
      <div className="flex flex-wrap items-end gap-3">
        <div className="w-32">
          <Field label={tt('play.maxTokens')} htmlFor="pg-mt">
            <input id="pg-mt" type="number" min={1} max={4000} className={inputCls} value={maxTokens} onChange={(e) => setMaxTokens(e.target.value)} />
          </Field>
        </div>
        <div className="w-32">
          <Field label={tt('play.temperature')} htmlFor="pg-temp">
            <input id="pg-temp" type="number" min={0} max={2} step="0.1" className={inputCls} value={temperature} onChange={(e) => setTemperature(e.target.value)} />
          </Field>
        </div>
        <Button variant="primary" disabled={!ready || run.isPending} onClick={() => run.mutate()}>
          {run.isPending ? tt('play.running') : tt('play.run')}
        </Button>
      </div>
      {!canWrite ? <p className="text-[12px] text-ink-500">{tt('guard.viewerNote')}</p> : null}
      <p className="text-[12px] text-ink-500">{tt('play.cost')}</p>
      <ErrorLine error={run.error} />
      {out ? (
        <div className="space-y-2" aria-live="polite">
          <div className="grid gap-3 lg:grid-cols-3">
            {out.results.map((r, i) => (
              <Card key={i} className="space-y-2 p-3">
                <h3 className="text-[13px] font-semibold">{r.label}</h3>
                <p className="text-[11.5px] text-ink-500">
                  {r.endpoint}
                  {r.prompt ? ` · ${r.prompt}` : ''}
                </p>
                {r.error ? (
                  <p role="alert" className="text-[13px] text-red-600 dark:text-red-400">{localizeCode(r.error, r.params ?? null, r.error)}</p>
                ) : (
                  <p className="whitespace-pre-wrap text-[13.5px]">{r.answer}</p>
                )}
                <p className="text-[11.5px] text-ink-500">
                  {tt('play.stats', { tin: r.tokens_in, tout: r.tokens_out, cost: r.cost_usd.toFixed(5), ms: r.latency_ms })}
                </p>
              </Card>
            ))}
          </div>
          {out.trace_id ? (
            <p className="text-[12.5px]">
              <Link className="underline" to={`/workspaces/${wsId}/models?tab=traces&trace=${out.trace_id}`}>{tt('play.openTrace')}</Link>
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
