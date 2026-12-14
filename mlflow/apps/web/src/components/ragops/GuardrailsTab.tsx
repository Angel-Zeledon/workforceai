/** Guardrails of the LLM gateway endpoints: per-endpoint policy, a try-it box and the events that fired. */
import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { Switch } from '@/components/ui/Switch';
import { llmApi } from '@/api/llmEndpoints';
import { ragopsApi } from '@/api/ragops';
import type { GuardAction, GuardrailConfig, GuardrailTry, RagSummary } from '@/api/ragops';
import { formatDateTime } from '@/i18n/format';
import { ErrorLine, Field, inputCls, useT } from './common';
import { useConfirmAction } from '@/components/useConfirmAction';

const PII_KINDS = ['email', 'phone', 'card', 'iban', 'ssn', 'ip', 'id_es', 'secret'] as const;

type Direction = 'input' | 'output';
type RuleName = 'pii' | 'toxicity' | 'jailbreak' | 'json_schema';

const RULES: Record<Direction, RuleName[]> = {
  input: ['pii', 'toxicity', 'jailbreak'],
  output: ['pii', 'toxicity', 'json_schema'],
};

type RuleBody = { action: GuardAction; kinds?: string[]; threshold?: number; schema?: Record<string, unknown> | null };

function getRule(cfg: GuardrailConfig, d: Direction, r: RuleName): RuleBody {
  return (cfg[d] as unknown as Record<string, RuleBody>)[r]!;
}

export function GuardrailsTab({ wsId, summary }: { wsId: string; summary: RagSummary }) {
  const { ask, dialog } = useConfirmAction();
  const tt = useT();
  const qc = useQueryClient();
  const canWrite = summary.can_write;
  const [endpointId, setEndpointId] = useState('');
  const [enabled, setEnabled] = useState(true);
  const [cfg, setCfg] = useState<GuardrailConfig | null>(null);
  const [schemaText, setSchemaText] = useState('');
  const [schemaError, setSchemaError] = useState(false);
  const [tryText, setTryText] = useState('');
  const [tryDir, setTryDir] = useState<Direction>('input');
  const [tried, setTried] = useState<GuardrailTry | null>(null);
  const [eventRule, setEventRule] = useState('');

  const endpoints = useQuery({ queryKey: ['llm-endpoints', wsId], queryFn: () => llmApi.endpoints(wsId) });
  const list = useQuery({ queryKey: ['ragops', wsId, 'guardrails'], queryFn: () => ragopsApi.guardrailList(wsId) });
  const chosen = endpointId || endpoints.data?.[0]?.id || '';
  const current = useQuery({
    queryKey: ['ragops', wsId, 'guardrails', chosen],
    queryFn: () => ragopsApi.guardrails(chosen),
    enabled: !!chosen,
  });
  const events = useQuery({
    queryKey: ['ragops', wsId, 'guardrail-events', chosen, eventRule],
    queryFn: () => ragopsApi.guardrailEvents(wsId, { endpoint_id: chosen || undefined, rule: eventRule || undefined, days: 7, limit: 30 }),
    enabled: !!chosen,
  });

  useEffect(() => {
    if (current.data) {
      setCfg(structuredClone(current.data.config));
      setEnabled(current.data.configured ? current.data.enabled : true);
      const s = current.data.config.output.json_schema.schema;
      setSchemaText(s ? JSON.stringify(s, null, 2) : '');
      setSchemaError(false);
      setTried(null);
    }
  }, [current.data]);

  const patchRule = (d: Direction, r: RuleName, p: Partial<RuleBody>) =>
    setCfg((c) => (c ? ({ ...c, [d]: { ...c[d], [r]: { ...getRule(c, d, r), ...p } } } as GuardrailConfig) : c));

  const withSchema = (c: GuardrailConfig): GuardrailConfig | null => {
    const text = schemaText.trim();
    if (!text) return { ...c, output: { ...c.output, json_schema: { ...c.output.json_schema, schema: null } } };
    try {
      const parsed = JSON.parse(text) as Record<string, unknown>;
      return { ...c, output: { ...c.output, json_schema: { ...c.output.json_schema, schema: parsed } } };
    } catch {
      return null;
    }
  };

  const save = useMutation({
    mutationFn: () => {
      const full = cfg ? withSchema(cfg) : null;
      if (!full) {
        setSchemaError(true);
        return Promise.reject(new Error(tt('guard.schemaInvalid')));
      }
      setSchemaError(false);
      return ragopsApi.putGuardrails(chosen, { enabled, config: full });
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['ragops', wsId, 'guardrails'] });
    },
  });
  const remove = useMutation({
    mutationFn: () => ragopsApi.deleteGuardrails(chosen),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['ragops', wsId, 'guardrails'] }),
  });
  const tryIt = useMutation({
    mutationFn: () => {
      const full = cfg ? withSchema(cfg) : null;
      if (!full) return Promise.reject(new Error(tt('guard.schemaInvalid')));
      return ragopsApi.tryGuardrails(wsId, { config: full, text: tryText, direction: tryDir });
    },
    onSuccess: setTried,
  });

  const actionOptions = (r: RuleName) =>
    (['off', 'flag', ...(r === 'pii' ? ['mask'] : []), 'block'] as GuardAction[]).map((a) => ({ value: a, label: tt(`guard.action.${a}`) }));

  const active = new Map((list.data ?? []).map((r) => [r.endpoint_id, r.active]));

  return (
    <>
      {dialog}
    <div className="space-y-4">
      <p className="text-[13px] text-ink-600 dark:text-ink-300">{tt('guard.intro')}</p>
      <p className="text-[12px] text-ink-500">{tt('guard.heuristicNote')}</p>
      <div className="max-w-sm">
        <Field label={tt('guard.endpoint')} htmlFor="gd-ep">
          <Select
            id="gd-ep"
            value={chosen}
            onChange={setEndpointId}
            options={(endpoints.data ?? []).map((e) => ({ value: e.id, label: active.get(e.id) ? `${e.name} · ${tt('guard.activeMark')}` : e.name }))}
          />
        </Field>
      </div>
      {endpoints.isSuccess && endpoints.data.length === 0 ? <p className="text-[13px]">{tt('guard.noEndpoints')}</p> : null}

      {cfg ? (
        <>
          <Card className="space-y-4 p-4">
            <div className="flex flex-wrap items-center gap-3">
              <h3 className="text-[13px] font-semibold">{tt('guard.policy')}</h3>
              <HelpTip id="ragops.guardrails" />
              <label className="ml-auto flex items-center gap-2 text-[13px]">
                {tt('guard.enabled')}
                <Switch checked={enabled} onChange={setEnabled} disabled={!canWrite} aria-label={tt('guard.enabled')} />
              </label>
            </div>
            {(['input', 'output'] as const).map((d) => (
              <fieldset key={d} className="space-y-3">
                <legend className="text-[12px] font-semibold uppercase tracking-wide text-ink-500">{tt(`guard.direction.${d}`)}</legend>
                {RULES[d].map((r) => {
                  const rule = getRule(cfg, d, r);
                  const id = `gd-${d}-${r}`;
                  return (
                    <div key={r} className="space-y-2 rounded-md border border-ink-200 p-3 dark:border-ink-700">
                      <div className="grid items-end gap-3 sm:grid-cols-3">
                        <Field label={tt(`guard.rule.${r}`)} htmlFor={id}>
                          <Select id={id} value={rule.action} disabled={!canWrite} onChange={(v) => patchRule(d, r, { action: v as GuardAction })} options={actionOptions(r)} />
                        </Field>
                        {r === 'toxicity' || r === 'jailbreak' ? (
                          <Field label={tt('guard.threshold')} htmlFor={`${id}-t`} hint={tt('guard.thresholdHint')}>
                            <input id={`${id}-t`} type="number" min={0} max={1} step="0.05" className={inputCls} disabled={!canWrite} value={rule.threshold ?? 0.6} onChange={(e) => patchRule(d, r, { threshold: Number(e.target.value) })} />
                          </Field>
                        ) : null}
                      </div>
                      {r === 'pii' ? (
                        <div className="flex flex-wrap gap-3">
                          {PII_KINDS.map((k) => (
                            <label key={k} className="flex items-center gap-1.5 text-[12.5px]">
                              <input
                                type="checkbox"
                                disabled={!canWrite}
                                checked={rule.kinds?.includes(k) ?? false}
                                onChange={(e) => patchRule(d, r, { kinds: e.target.checked ? [...(rule.kinds ?? []), k] : (rule.kinds ?? []).filter((x) => x !== k) })}
                              />
                              {tt(`guard.pii.${k}`)}
                            </label>
                          ))}
                        </div>
                      ) : null}
                      {r === 'json_schema' ? (
                        <Field label={tt('guard.schema')} htmlFor="gd-schema" hint={tt('guard.schemaHint')}>
                          <textarea id="gd-schema" rows={5} spellCheck={false} className={`${inputCls} font-mono`} disabled={!canWrite} value={schemaText} onChange={(e) => setSchemaText(e.target.value)} aria-invalid={schemaError} />
                        </Field>
                      ) : null}
                    </div>
                  );
                })}
              </fieldset>
            ))}
            <fieldset className="space-y-2">
              <legend className="text-[12px] font-semibold uppercase tracking-wide text-ink-500">{tt('guard.judgeTitle')}</legend>
              <p className="text-[12px] text-ink-500">{tt('guard.judgeBody')}</p>
              <div className="max-w-sm">
                <Field label={tt('guard.judgeEndpoint')} htmlFor="gd-judge">
                  <Select
                    id="gd-judge"
                    disabled={!canWrite}
                    value={cfg.llm_judge.endpoint ?? ''}
                    onChange={(v) => setCfg({ ...cfg, llm_judge: { ...cfg.llm_judge, endpoint: v || null } })}
                    options={[{ value: '', label: tt('guard.judgeNone') }, ...(endpoints.data ?? []).filter((e) => e.enabled).map((e) => ({ value: e.name, label: e.name }))]}
                  />
                </Field>
              </div>
            </fieldset>
            <p className="text-[12px] text-ink-500">{tt('guard.streamNote')}</p>
            {canWrite ? (
              <div className="flex gap-2">
                <Button variant="primary" disabled={save.isPending} onClick={() => save.mutate()}>
                  {save.isPending ? tt('common.saving') : tt('common.save')}
                </Button>
                {current.data?.configured ? <Button disabled={remove.isPending} onClick={() => ask({ kind: 'remove', onConfirm: () => remove.mutate() })}>{tt('guard.remove')}</Button> : null}
              </div>
            ) : (
              <p className="text-[12px] text-ink-500">{tt('guard.viewerNote')}</p>
            )}
            {save.isSuccess ? <p role="status" className="text-[13px] text-emerald-700 dark:text-emerald-400">{tt('guard.saved')}</p> : null}
            <ErrorLine error={save.error ?? remove.error} />
          </Card>

          <Card className="space-y-3 p-4">
            <h3 className="text-[13px] font-semibold">{tt('guard.tryTitle')}</h3>
            <p className="text-[12px] text-ink-500">{tt('guard.tryBody')}</p>
            <div className="max-w-xs">
              <Field label={tt('guard.tryDirection')} htmlFor="gd-dir">
                <Select id="gd-dir" value={tryDir} onChange={(v) => setTryDir(v as Direction)} options={[{ value: 'input', label: tt('guard.direction.input') }, { value: 'output', label: tt('guard.direction.output') }]} />
              </Field>
            </div>
            <Field label={tt('guard.tryText')} htmlFor="gd-text">
              <textarea id="gd-text" rows={3} className={inputCls} value={tryText} onChange={(e) => setTryText(e.target.value)} maxLength={20000} />
            </Field>
            <Button disabled={!tryText.trim() || tryIt.isPending} onClick={() => tryIt.mutate()}>{tt('guard.tryRun')}</Button>
            <ErrorLine error={tryIt.error} />
            {tried ? (
              <div className="space-y-1.5 text-[13px]" aria-live="polite">
                <p>{tried.blocked ? <span className="pill-danger">{tt('guard.wouldBlock')}</span> : <span className="pill-success">{tt('guard.wouldPass')}</span>}</p>
                {tried.findings.length === 0 ? <p>{tt('guard.noFindings')}</p> : null}
                <ul className="list-disc pl-5">
                  {tried.findings.map((f, i) => (
                    <li key={i}>
                      {tt(`guard.rule.${f.rule}`, { defaultValue: f.rule })} → {tt(`guard.action.${f.action}`, { defaultValue: f.action })}
                      {f.score != null ? ` (${f.score.toFixed(2)})` : ''}
                      {f.detail ? ` · ${f.detail}` : ''}
                    </li>
                  ))}
                </ul>
                {tried.text_after !== tryText ? (
                  <div>
                    <p className="text-[12px] text-ink-500">{tt('guard.afterMask')}</p>
                    <p className="whitespace-pre-wrap rounded border border-ink-200 p-2 dark:border-ink-700">{tried.text_after}</p>
                  </div>
                ) : null}
              </div>
            ) : null}
          </Card>

          <Card className="space-y-3 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-[13px] font-semibold">{tt('guard.eventsTitle')}</h3>
              <div className="w-48">
                <Select
                  aria-label={tt('guard.eventsRule')}
                  value={eventRule}
                  onChange={setEventRule}
                  options={[{ value: '', label: tt('guard.allRules') }, ...(['pii', 'toxicity', 'jailbreak', 'json_schema'] as const).map((r) => ({ value: r, label: tt(`guard.rule.${r}`) }))]}
                />
              </div>
            </div>
            <p className="text-[12px] text-ink-500">{tt('guard.eventsNote')}</p>
            {events.data && events.data.items.length === 0 ? <p className="text-[13px]">{tt('guard.noEvents')}</p> : null}
            {events.data && events.data.items.length > 0 ? (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-[12.5px]">
                  <caption className="sr-only">{tt('guard.eventsTitle')}</caption>
                  <thead>
                    <tr className="border-b border-ink-200 text-ink-500 dark:border-ink-700">
                      <th scope="col" className="py-1 pr-3">{tt('guard.col.when')}</th>
                      <th scope="col" className="py-1 pr-3">{tt('guard.col.direction')}</th>
                      <th scope="col" className="py-1 pr-3">{tt('guard.col.rule')}</th>
                      <th scope="col" className="py-1 pr-3">{tt('guard.col.action')}</th>
                      <th scope="col" className="py-1">{tt('guard.col.score')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {events.data.items.map((e) => (
                      <tr key={e.id} className="border-b border-ink-100 dark:border-ink-800">
                        <td className="py-1 pr-3">{formatDateTime(e.created_at)}</td>
                        <td className="py-1 pr-3">{tt(`guard.direction.${e.direction}`, { defaultValue: e.direction })}</td>
                        <td className="py-1 pr-3">{tt(`guard.rule.${e.rule}`, { defaultValue: e.rule })}</td>
                        <td className="py-1 pr-3">{tt(`guard.action.${e.action}`, { defaultValue: e.action })}</td>
                        <td className="py-1 tabular-nums">{e.score == null ? '—' : e.score.toFixed(2)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : null}
          </Card>
        </>
      ) : null}
    </div>
    </>
  );
}
