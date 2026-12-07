import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Plus, Trash2 } from 'lucide-react';
import { Dialog } from '@/components/Dialog';
import { HelpTip } from '@/components/ui/HelpTip';
import { errorMessage } from '@/api/client';
import { evalApi } from '@/api/llmEval';
import type { EvalCheck, EvalLimits, EvalSet } from '@/api/llmEval';
import type { LlmEndpoint } from '@/api/llmEndpoints';
import { parseNumber } from './format';

interface Cand {
  endpoint: string;
  label: string;
  system: string;
}

type CheckType = EvalCheck['type'];

export interface RunDialogProps {
  open: boolean;
  onClose: () => void;
  wsId: string;
  set: EvalSet;
  endpoints: LlmEndpoint[];
  limits: EvalLimits;
  onStarted: (runId: string) => void;
}

/** Build the check list from the form; returns an error key when something is missing. */
export function buildChecks(
  types: Set<CheckType>,
  form: { pattern: string; contains: string; schema: string; absTol: string; relTol: string },
): { checks: EvalCheck[]; error?: 'schema' | 'pattern' } {
  const checks: EvalCheck[] = [];
  for (const type of ['exact', 'contains', 'regex', 'json_valid', 'json_schema', 'numeric'] as CheckType[]) {
    if (!types.has(type)) continue;
    if (type === 'regex') {
      if (!form.pattern.trim()) return { checks, error: 'pattern' };
      checks.push({ type, pattern: form.pattern });
    } else if (type === 'contains') {
      checks.push(form.contains.trim() ? { type, value: form.contains } : { type });
    } else if (type === 'json_schema') {
      try {
        const schema = JSON.parse(form.schema) as Record<string, unknown>;
        checks.push({ type, schema });
      } catch {
        return { checks, error: 'schema' };
      }
    } else if (type === 'numeric') {
      checks.push({ type, abs_tol: parseNumber(form.absTol) ?? 0, rel_tol: parseNumber(form.relTol) ?? 0 });
    } else {
      checks.push({ type });
    }
  }
  return { checks };
}

export function RunDialog({ open, onClose, wsId, set, endpoints, limits, onStarted }: RunDialogProps) {
  const { t } = useTranslation('llm');
  const qc = useQueryClient();
  const first = endpoints[0]?.name ?? '';
  const [cands, setCands] = useState<Cand[]>([{ endpoint: first, label: '', system: '' }]);
  const [types, setTypes] = useState<Set<CheckType>>(new Set(['exact']));
  const [form, setForm] = useState({ pattern: '', contains: '', schema: '{"type": "object"}', absTol: '0', relTol: '0' });
  const [judgeOn, setJudgeOn] = useState(false);
  const [judgeEp, setJudgeEp] = useState(first);
  const [rubric, setRubric] = useState('');
  const [budget, setBudget] = useState(String(limits.default_budget_usd));
  const [formError, setFormError] = useState<string | null>(null);
  const start = useMutation({
    mutationFn: () => {
      const { checks, error } = buildChecks(types, form);
      if (error) throw new Error(t(`eval.run.err.${error}`));
      if (!checks.length && !judgeOn) throw new Error(t('eval.run.err.nothing'));
      return evalApi.startRun(set.id, {
        candidates: cands.map((c) => ({
          endpoint: c.endpoint,
          ...(c.label.trim() ? { label: c.label.trim() } : {}),
          ...(c.system.trim() ? { system_prompt: c.system.trim() } : {}),
        })),
        checks,
        judge: judgeOn ? { endpoint: judgeEp, rubric: rubric.trim(), pass_score: 0.7 } : null,
        budget_usd: parseNumber(budget) ?? undefined,
      });
    },
    onSuccess: (run) => {
      void qc.invalidateQueries({ queryKey: ['llm-eval-runs', wsId] });
      onStarted(run.id);
      onClose();
    },
    onError: (e) => setFormError(errorMessage(e)),
  });
  const toggle = (type: CheckType) =>
    setTypes((cur) => {
      const next = new Set(cur);
      if (next.has(type)) next.delete(type);
      else next.add(type);
      return next;
    });
  const setCand = (i: number, patch: Partial<Cand>) =>
    setCands((cur) => cur.map((c, j) => (j === i ? { ...c, ...patch } : c)));

  return (
    <Dialog
      open={open}
      onClose={onClose}
      size="lg"
      title={t('eval.run.title', { name: set.name })}
      footer={
        <>
          <button type="button" className="btn-secondary" onClick={onClose}>{t('eval.cancelDialog')}</button>
          <button
            type="button"
            className="btn-primary"
            disabled={start.isPending || cands.some((c) => !c.endpoint) || (judgeOn && !rubric.trim())}
            onClick={() => { setFormError(null); start.mutate(); }}
          >
            {t('eval.run.start')}
          </button>
        </>
      }
    >
      <div className="space-y-5">
        <section className="space-y-2">
          <h4 className="text-sm font-semibold">{t('eval.run.candidates')} <HelpTip id="workspace.llmCandidate" /></h4>
          <p className="hint">{t('eval.run.candidatesHint')}</p>
          {cands.map((c, i) => (
            <div key={i} className="card-tight grid gap-2 sm:grid-cols-[1fr_1fr_auto]">
              <label className="text-xs">
                {t('eval.run.endpoint')}
                <select className="input mt-1" value={c.endpoint} onChange={(e) => setCand(i, { endpoint: e.target.value })}>
                  {endpoints.map((e) => (
                    <option key={e.id} value={e.name} data-i18n-ignore>{e.name} ({e.primary_model})</option>
                  ))}
                </select>
              </label>
              <label className="text-xs">
                {t('eval.run.label')}
                <input className="input mt-1" value={c.label} maxLength={80} onChange={(e) => setCand(i, { label: e.target.value })} />
              </label>
              {cands.length > 1 && (
                <button type="button" className="btn-ghost self-end" aria-label={t('eval.run.removeCandidate')} onClick={() => setCands((cur) => cur.filter((_, j) => j !== i))}>
                  <Trash2 className="h-4 w-4" aria-hidden />
                </button>
              )}
              <label className="text-xs sm:col-span-3">
                {t('eval.run.systemPrompt')}
                <textarea className="input mt-1 min-h-[3rem]" rows={2} maxLength={4000} value={c.system} placeholder={t('eval.run.systemPromptPlaceholder')} onChange={(e) => setCand(i, { system: e.target.value })} />
              </label>
            </div>
          ))}
          {cands.length < limits.max_candidates && (
            <button type="button" className="btn-secondary text-xs" onClick={() => setCands((cur) => [...cur, { endpoint: first, label: '', system: '' }])}>
              <Plus className="mr-1 inline h-3.5 w-3.5" aria-hidden />
              {t('eval.run.addCandidate')}
            </button>
          )}
        </section>

        <section className="space-y-2">
          <h4 className="text-sm font-semibold">{t('eval.run.checks')} <HelpTip id="workspace.llmCheck" /></h4>
          <div className="grid gap-1 sm:grid-cols-2">
            {(['exact', 'contains', 'regex', 'json_valid', 'json_schema', 'numeric'] as CheckType[]).map((type) => (
              <label key={type} className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={types.has(type)} onChange={() => toggle(type)} />
                {t(`eval.check.${type}`)}
              </label>
            ))}
          </div>
          <p className="hint">{t('eval.run.checksHint')}</p>
          {types.has('contains') && (
            <label className="block text-xs">{t('eval.run.containsValue')}
              <input className="input mt-1" value={form.contains} onChange={(e) => setForm({ ...form, contains: e.target.value })} />
            </label>
          )}
          {types.has('regex') && (
            <label className="block text-xs">{t('eval.run.pattern')}
              <input className="input mt-1 font-mono" value={form.pattern} maxLength={200} onChange={(e) => setForm({ ...form, pattern: e.target.value })} />
            </label>
          )}
          {types.has('json_schema') && (
            <label className="block text-xs">{t('eval.run.schema')}
              <textarea className="input mt-1 font-mono" rows={3} value={form.schema} onChange={(e) => setForm({ ...form, schema: e.target.value })} />
            </label>
          )}
          {types.has('numeric') && (
            <div className="grid grid-cols-2 gap-2">
              <label className="text-xs">{t('eval.run.absTol')}
                <input className="input mt-1" inputMode="decimal" value={form.absTol} onChange={(e) => setForm({ ...form, absTol: e.target.value })} />
              </label>
              <label className="text-xs">{t('eval.run.relTol')}
                <input className="input mt-1" inputMode="decimal" value={form.relTol} onChange={(e) => setForm({ ...form, relTol: e.target.value })} />
              </label>
            </div>
          )}
        </section>

        <section className="space-y-2">
          <label className="flex items-center gap-2 text-sm font-semibold">
            <input type="checkbox" checked={judgeOn} onChange={(e) => setJudgeOn(e.target.checked)} />
            {t('eval.run.judge')} <HelpTip id="workspace.llmJudge" />
          </label>
          {judgeOn && (
            <div className="space-y-2">
              <p className="hint">{t('eval.run.judgeHint')}</p>
              <label className="block text-xs">{t('eval.run.judgeEndpoint')}
                <select className="input mt-1" value={judgeEp} onChange={(e) => setJudgeEp(e.target.value)}>
                  {endpoints.map((e) => (<option key={e.id} value={e.name} data-i18n-ignore>{e.name}</option>))}
                </select>
              </label>
              <label className="block text-xs">{t('eval.run.rubric')} <HelpTip id="workspace.llmRubric" />
                <textarea className="input mt-1" rows={3} maxLength={2000} value={rubric} placeholder={t('eval.run.rubricPlaceholder')} onChange={(e) => setRubric(e.target.value)} />
              </label>
            </div>
          )}
        </section>

        <section className="space-y-1">
          <label className="block text-sm font-semibold">{t('eval.run.budget')} <HelpTip id="workspace.llmRunBudget" />
            <input className="input mt-1 max-w-[10rem]" inputMode="decimal" value={budget} onChange={(e) => setBudget(e.target.value)} />
          </label>
          <p className="hint">{t('eval.run.budgetHint', { max: limits.max_budget_usd, rows: set.row_count })}</p>
        </section>
        {formError && <p role="alert" className="error">{formError}</p>}
      </div>
    </Dialog>
  );
}
