/**
 * Models step, classification with a text column: add LLM candidates from the workspace's
 * LLM endpoints next to the classic algorithms. Shows the fixed prompt (read-only), the
 * rows every model is scored on, and the estimated cost the user must confirm.
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useQuery } from '@tanstack/react-query';
import { Plus, X } from 'lucide-react';
import { useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { llmVsApi, type LlmVsEstimate, type LlmVsPreview } from '@/api/llmVs';
import type { LlmCandidateSpec, LlmSelection } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Checkbox } from '@/components/ui/Checkbox';
import { CodeBox } from '@/components/ui/CodeBox';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { formatUsd } from './format';

export interface LlmCandidatesPanelProps {
  specId: string;
  dataSourceId: string | null;
  llm: LlmSelection | undefined;
  /** `undefined` removes the block (no candidates left). */
  onChange: (llm: LlmSelection | undefined) => void;
  /** USD the user confirmed for the current estimate, or `null`. */
  confirmedUsd: number | null;
  onConfirm: (usd: number | null) => void;
  disabled?: boolean;
}

const MAX_CANDIDATES = 5;

export function LlmCandidatesPanel({
  specId,
  dataSourceId,
  llm,
  onChange,
  confirmedUsd,
  onConfirm,
  disabled,
}: LlmCandidatesPanelProps) {
  const { t } = useTranslation('studio');
  const candidates = llm?.candidates ?? [];
  const key = JSON.stringify(llm ?? null);
  const preview = useQuery({
    queryKey: ['llm-vs', 'preview', specId, dataSourceId, key],
    queryFn: () => llmVsApi.preview(specId, { data_source_id: dataSourceId, llm: llm ?? null }),
    enabled: !!specId && !!dataSourceId,
    staleTime: 30_000,
    retry: false,
  });
  const data = preview.data;
  const total = data?.total_cost_usd ?? null;

  // A new estimate asks for a new confirmation (a free one, a local model, needs none).
  useEffect(() => {
    onConfirm(candidates.length > 0 && total === 0 ? 0 : null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [total, candidates.length]);

  if (!data) return null;
  if (!data.available) {
    if (data.reason !== 'no_text_column' && data.reason !== 'group_split') return null;
    return (
      <p className="mt-4 text-[12.5px] text-ink-500 dark:text-ink-400">
        {data.reason === 'no_text_column' ? t('llm.reason.no_text_column') : t('llm.reason.group_split')}
      </p>
    );
  }

  const cfg: LlmSelection = {
    text_column: llm?.text_column ?? data.text_column,
    max_rows: llm?.max_rows ?? data.default_rows,
    candidates,
  };
  const set = (next: Partial<LlmSelection>) => {
    const merged = { ...cfg, ...next };
    onChange(merged.candidates.length === 0 ? undefined : merged);
  };
  const setCandidate = (i: number, patch: Partial<LlmCandidateSpec>) =>
    set({
      candidates: candidates.map((c, j) => {
        if (j !== i) return c;
        const next = { ...c, ...patch };
        if (next.mode === 'few_shot' && !next.k) next.k = 4;
        if (next.mode === 'zero_shot') delete next.k;
        return next;
      }),
    });
  const add = () =>
    set({
      candidates: [...candidates, { alias: data.endpoints[0]?.alias ?? '', mode: 'zero_shot' }],
    });

  return (
    <Card
      className="mt-4"
      header={
        <>
          <span>{t('llm.title')}</span>
          <HelpTip id="studio.llmCandidate" />
        </>
      }
    >
      <p className="text-[13px] text-ink-600 dark:text-ink-300">{t('llm.lead')}</p>

      {candidates.length > 0 && (
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <HelpLabel help="deploy.llmTextCol" label={t('llm.textColumn')} className="block text-[12.5px] font-medium text-ink-700 dark:text-ink-200">
            <Select
              className="mt-1"
              aria-label={t('llm.textColumn')}
              value={cfg.text_column ?? ''}
              onChange={(v) => set({ text_column: v })}
              options={data.text_columns.map((c) => ({ value: c, label: c }))}
              disabled={disabled}
            />
          </HelpLabel>
          <HelpLabel help="deploy.llmRows" label={t('llm.rows')} className="block text-[12.5px] font-medium text-ink-700 dark:text-ink-200">
            <input
              type="number"
              min={1}
              max={data.max_rows}
              value={cfg.max_rows}
              disabled={disabled}
              onChange={(e) =>
                set({ max_rows: Math.max(1, Math.min(data.max_rows, Number(e.target.value) || 1)) })
              }
              className="mt-1 w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] dark:border-ink-700 dark:bg-ink-900"
            />
            {data.sample_rows != null && data.holdout_rows != null && (
              <span className="mt-1 block font-normal text-ink-500 dark:text-ink-400">
                {t('llm.rowsHint', { sample: data.sample_rows, holdout: data.holdout_rows })}
              </span>
            )}
          </HelpLabel>
        </div>
      )}

      <ul className="mt-3 space-y-2">
        {candidates.map((c, i) => (
          <li
            key={`${c.alias}-${c.mode}-${c.k ?? 0}-${i}`}
            className="rounded-lg border border-ink-200 p-2.5 dark:border-ink-800"
          >
            <div className="flex flex-wrap items-end gap-2">
              <div className="flex items-center gap-1">
                <label className="min-w-[8rem] flex-1 text-[12.5px] font-medium text-ink-700 dark:text-ink-200">
                {t('llm.endpoint')}
                <Select
                  className="mt-1"
                  aria-label={t('llm.endpoint')}
                  value={c.alias}
                  onChange={(v) => setCandidate(i, { alias: v })}
                  options={data.endpoints.map((e) => ({
                    value: e.alias,
                    label: `${e.alias} (${e.model})`,
                  }))}
                  disabled={disabled}
                />
              </label>
                <HelpTip id="workspace.llmEndpoint" />
              </div>
              <HelpLabel help="studio.llmFewShot" label={<span className="inline-flex items-center gap-1">
                  {t('llm.mode')}
                  
                </span>} className="min-w-[8rem] flex-1 text-[12.5px] font-medium text-ink-700 dark:text-ink-200">
<Select
                  className="mt-1"
                  aria-label={t('llm.mode')}
                  value={c.mode}
                  onChange={(v) => setCandidate(i, { mode: v as LlmCandidateSpec['mode'] })}
                  options={[
                    { value: 'zero_shot', label: t('llm.modes.zero_shot') },
                    { value: 'few_shot', label: t('llm.modes.few_shot') },
                  ]}
                  disabled={disabled}
                />
</HelpLabel>
              {c.mode === 'few_shot' && (
                <div className="flex items-center gap-1">
                  <label className="w-24 text-[12.5px] font-medium text-ink-700 dark:text-ink-200">
                  {t('llm.shots')}
                  <input
                    type="number"
                    min={1}
                    max={data.max_shots}
                    value={c.k ?? 4}
                    disabled={disabled}
                    onChange={(e) =>
                      setCandidate(i, {
                        k: Math.max(1, Math.min(data.max_shots, Number(e.target.value) || 1)),
                      })
                    }
                    className="mt-1 w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] dark:border-ink-700 dark:bg-ink-900"
                  />
                </label>
                  <HelpTip id="studio.llmFewShot" />
                </div>
              )}
              <Button
                icon={X}
                aria-label={t('llm.remove', { n: i + 1 })}
                disabled={disabled}
                onClick={() => set({ candidates: candidates.filter((_, j) => j !== i) })}
              />
            </div>
            <EstimateLine estimate={data.estimates[i]} />
          </li>
        ))}
      </ul>

      <div className="mt-3 flex flex-wrap items-center gap-3">
        <Button
          icon={Plus}
          onClick={add}
          disabled={disabled || candidates.length >= MAX_CANDIDATES || data.endpoints.length === 0}
        >
          {t('llm.add')}
        </Button>
      </div>

      {candidates.length > 0 && (
        <ConfirmCost
          total={total}
          confirmed={confirmedUsd}
          onConfirm={onConfirm}
          disabled={disabled}
        />
      )}
      <TemplateBox template={data.template} />
    </Card>
  );
}

function EstimateLine({ estimate }: { estimate: LlmVsEstimate | undefined }) {
  const { t } = useTranslation('studio');
  if (!estimate) return null;
  let text: string;
  let warn = false;
  if (!estimate.price_known) {
    text = t('llm.priceUnknown');
    warn = true;
  } else if (!estimate.fits_budget) {
    text = t('llm.overBudget', { left: formatUsd(estimate.budget_remaining_usd ?? 0) });
    warn = true;
  } else if (estimate.local && (estimate.cost_usd ?? 0) === 0) {
    text = t('llm.estimateLocal', { rows: estimate.rows });
  } else {
    text = t('llm.estimate', { cost: formatUsd(estimate.cost_usd ?? 0), rows: estimate.rows });
  }
  return (
    <p
      className={`mt-1.5 text-[12.5px] ${warn ? 'text-danger-700 dark:text-danger-400' : 'text-ink-500 dark:text-ink-400'}`}
    >
      {text}
    </p>
  );
}

function ConfirmCost({
  total,
  confirmed,
  onConfirm,
  disabled,
}: {
  total: number | null;
  confirmed: number | null;
  onConfirm: (usd: number | null) => void;
  disabled?: boolean;
}) {
  const { t } = useTranslation('studio');
  if (total === null) return null;
  if (total === 0) {
    return <p className="mt-3 text-[12.5px] text-ink-500 dark:text-ink-400">{t('llm.totalFree')}</p>;
  }
  const checked = confirmed !== null && confirmed >= total;
  return (
    <div className="mt-3 rounded-lg bg-ink-50 p-2.5 dark:bg-ink-800/50">
      <p className="text-[13px] font-medium text-ink-800 dark:text-ink-100">
        {t('llm.total', { cost: formatUsd(total) })}
      </p>
      <div className="flex items-center gap-1">
        <label className="mt-1.5 flex items-start gap-2 text-[13px] text-ink-700 dark:text-ink-200">
        <Checkbox
          checked={checked}
          disabled={disabled}
          onChange={(v) => onConfirm(v ? total : null)}
          aria-label={t('llm.confirm', { cost: formatUsd(total) })}
        />
        <span>{t('llm.confirm', { cost: formatUsd(total) })}</span>
      </label>
        <HelpTip id="data.extractPrivacy" />
      </div>
    </div>
  );
}

function TemplateBox({ template }: { template: LlmVsPreview['template'] }) {
  const { t } = useTranslation('studio');
  return (
    <details className="mt-3">
      <summary className="cursor-pointer text-[13px] font-medium text-ink-700 dark:text-ink-200">
        {t('llm.template.title')}
      </summary>
      <p className="mt-1.5 text-[12.5px] text-ink-500 dark:text-ink-400">{t('llm.template.lead')}</p>
      <p className="mt-2 text-[12px] font-medium text-ink-600 dark:text-ink-300">
        {t('llm.template.system')}
      </p>
      <CodeBox raw compact className="mt-1 whitespace-pre-wrap">
        {template.system}
      </CodeBox>
      <p className="mt-2 text-[12px] font-medium text-ink-600 dark:text-ink-300">
        {t('llm.template.user')}
      </p>
      <CodeBox raw compact className="mt-1 whitespace-pre-wrap">
        {template.user}
      </CodeBox>
    </details>
  );
}
