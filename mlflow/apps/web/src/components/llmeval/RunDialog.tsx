import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Plus, Trash2 } from 'lucide-react';
import { Dialog } from '@/components/Dialog';
import { HelpTip } from '@/components/ui/HelpTip';
import { errorMessage } from '@/api/client';
import { evalApi } from '@/api/llmEval';
import type { EvalLimits, EvalSet } from '@/api/llmEval';
import type { LlmEndpoint } from '@/api/llmEndpoints';
import { buildChecks } from './checks';
import type { CheckType } from './checks';
import { readNumber } from '@/lib/numberText';

interface Cand {
  endpoint: string;
  label: string;
  system: string;
}

export interface RunDialogProps {
  open: boolean;
  onClose: () => void;
  wsId: string;
  set: EvalSet;
  endpoints: LlmEndpoint[];
  limits: EvalLimits;
  onStarted: (runId: string) => void;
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
    mutationFn: async () => {
      const { checks, error } = buildChecks(types, form, { absTol: t('eval.run.absTol'), relTol: t('eval.run.relTol') });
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
        budget_usd: readNumber(budget, t('eval.run.budget')) ?? undefined,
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
              <div className="flex items-center gap-1">
                <label className="text-xs">
                {t('eval.run.endpoint')}
                <select className="input mt-1" value={c.endpoint} onChange={(e) => setCand(i, { endpoint: e.target.value })}>
                  {endpoints.map((e) => (
                    <option key={e.id} value={e.name} data-i18n-ignore>{e.name} ({e.primary_model})</option>
                  ))}
                </select>
              </label>
                <HelpTip id="workspace.llmEndpoint" />
              </div>
              <div className="flex items-center gap-1">
                <label className="text-xs">
                {t('eval.run.label')}
                <input className="input mt-1" value={c.label} maxLength={80} onChange={(e) => setCand(i, { label: e.target.value })} />
              </label>
                <HelpTip id="deploy.llmRunLabel" />
              </div>
              {cands.length > 1 && (
                <button type="button" className="btn-ghost self-end" aria-label={t('eval.run.removeCandidate')} onClick={() => setCands((cur) => cur.filter((_, j) => j !== i))}>
                  <Trash2 className="h-4 w-4" aria-hidden />
                </button>
              )}
              <div className="flex items-center gap-1">
                <label className="text-xs sm:col-span-3">
                {t('eval.run.systemPrompt')}
                <textarea className="input mt-1 min-h-[3rem]" rows={2} maxLength={4000} value={c.system} placeholder={t('eval.run.systemPromptPlaceholder')} onChange={(e) => setCand(i, { system: e.target.value })} />
              </label>
                <HelpTip id="deploy.llmSystemPrompt" />
              </div>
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
            <HelpLabel help="deploy.llmCheckContains" label={t('eval.run.containsValue')} className="block text-xs">
              <input className="input mt-1" value={form.contains} onChange={(e) => setForm({ ...form, contains: e.target.value })} />
            </HelpLabel>
          )}
          {types.has('regex') && (
            <HelpLabel help="deploy.llmCheckPattern" label={t('eval.run.pattern')} className="block text-xs">
              <input className="input mt-1 font-mono" value={form.pattern} maxLength={200} onChange={(e) => setForm({ ...form, pattern: e.target.value })} />
            </HelpLabel>
          )}
          {types.has('json_schema') && (
            <HelpLabel help="deploy.llmCheckSchema" label={t('eval.run.schema')} className="block text-xs">
              <textarea className="input mt-1 font-mono" rows={3} value={form.schema} onChange={(e) => setForm({ ...form, schema: e.target.value })} />
            </HelpLabel>
          )}
          {types.has('numeric') && (
            <div className="grid grid-cols-2 gap-2">
              <div className="flex items-center gap-1">
                <label className="text-xs">{t('eval.run.absTol')}
                <input className="input mt-1" inputMode="decimal" value={form.absTol} onChange={(e) => setForm({ ...form, absTol: e.target.value })} />
              </label>
                <HelpTip id="deploy.llmCheckTol" />
              </div>
              <div className="flex items-center gap-1">
                <label className="text-xs">{t('eval.run.relTol')}
                <input className="input mt-1" inputMode="decimal" value={form.relTol} onChange={(e) => setForm({ ...form, relTol: e.target.value })} />
              </label>
                <HelpTip id="deploy.llmCheckTol" />
              </div>
            </div>
          )}
        </section>

        <section className="space-y-2">
          <span className="inline-flex items-center gap-1"><label className="flex items-center gap-2 text-sm font-semibold">
            <input type="checkbox" checked={judgeOn} onChange={(e) => setJudgeOn(e.target.checked)} />
            {t('eval.run.judge')}</label><HelpTip id="workspace.llmJudge" /></span>
          {judgeOn && (
            <div className="space-y-2">
              <p className="hint">{t('eval.run.judgeHint')}</p>
              <label className="block text-xs">{t('eval.run.judgeEndpoint')}
                <select className="input mt-1" value={judgeEp} onChange={(e) => setJudgeEp(e.target.value)}>
                  {endpoints.map((e) => (<option key={e.id} value={e.name} data-i18n-ignore>{e.name}</option>))}
                </select>
              </label>
              <HelpLabel help="workspace.llmRubric" label={<>{t('eval.run.rubric')}</>} className="block text-xs">
<textarea className="input mt-1" rows={3} maxLength={2000} value={rubric} placeholder={t('eval.run.rubricPlaceholder')} onChange={(e) => setRubric(e.target.value)} />
</HelpLabel>
            </div>
          )}
        </section>

        <section className="space-y-1">
          <HelpLabel help="workspace.llmRunBudget" label={<>{t('eval.run.budget')}</>} className="block text-sm font-semibold">
<input className="input mt-1 max-w-[10rem]" inputMode="decimal" value={budget} onChange={(e) => setBudget(e.target.value)} />
</HelpLabel>
          <p className="hint">{t('eval.run.budgetHint', { max: limits.max_budget_usd, rows: set.row_count })}</p>
        </section>
        {formError && <p role="alert" className="error">{formError}</p>}
      </div>
    </Dialog>
  );
}
