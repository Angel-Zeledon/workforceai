/** Sensitivity suggestions: rules first, an advisory LLM on request. Nothing is applied until the person accepts. */
import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { catalogApi } from '@/api/catalog';
import type { Suggestion, Suggestions } from '@/api/catalog';
import { Button } from '@/components/ui/Button';
import { Checkbox } from '@/components/ui/Checkbox';
import { HelpTip } from '@/components/ui/HelpTip';
import { ErrorLine, Section, SensitivityBadge } from './common';
import { useC } from './helpers';

export function SuggestionsCard({ dataSourceId, canWrite }: { dataSourceId: string; canWrite: boolean }) {
  const c = useC();
  const qc = useQueryClient();
  const [result, setResult] = useState<Suggestions | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const ask = useMutation({
    mutationFn: (useLlm: boolean) => catalogApi.suggest(dataSourceId, useLlm),
    onSuccess: (r) => {
      setResult(r);
      setPicked(new Set(r.suggestions.map((s) => s.column)));
    },
  });
  const apply = useMutation({
    mutationFn: () => {
      const chosen = (result?.suggestions ?? []).filter((s) => picked.has(s.column));
      return catalogApi.bulkColumns(
        dataSourceId,
        chosen.map((s) => ({ column: s.column, sensitivity: s.sensitivity, sensitivity_source: s.source })),
      );
    },
    onSuccess: () => {
      setResult(null);
      void qc.invalidateQueries({ queryKey: ['catalog'] });
    },
  });
  if (!canWrite) return null;
  const toggle = (col: string) =>
    setPicked((cur) => {
      const next = new Set(cur);
      if (next.has(col)) next.delete(col);
      else next.add(col);
      return next;
    });
  const why = (s: Suggestion) => (s.source === 'llm' ? (s.reason ?? c('suggest.byLlm')) : c(`suggest.rule.${s.rule ?? 'name'}`, { defaultValue: s.rule ?? '' }));

  return (
    <Section title={c('suggest.title')} help="catalog.suggestions">
      <p className="text-[13px] text-ink-600 dark:text-ink-300">{c('suggest.intro')}</p>
      <div className="flex flex-wrap gap-2">
        <Button disabled={ask.isPending} onClick={() => ask.mutate(false)}>
          {c('suggest.byRules')}
        </Button>
        <Button disabled={ask.isPending} onClick={() => ask.mutate(true)}>
          {c('suggest.withLlm')}
        </Button>
        <HelpTip id="catalog.llmAdvice" />
      </div>
      <ErrorLine error={ask.error ?? apply.error} />
      {result?.llm_fallback ? (
        <p role="status" className="text-[12.5px] text-ink-600 dark:text-ink-300">
          {c(`suggest.fallback.${result.llm_fallback}`)}
        </p>
      ) : null}
      {result && result.suggestions.length === 0 ? <p className="text-[13px] text-ink-500">{c('suggest.none')}</p> : null}
      {result && result.suggestions.length > 0 ? (
        <>
          <ul className="space-y-1">
            {result.suggestions.map((s) => (
              <li key={s.column} className="flex flex-wrap items-center gap-2 text-[13px]">
                <Checkbox
                  checked={picked.has(s.column)}
                  onChange={() => toggle(s.column)}
                  aria-label={c('suggest.accept', { name: s.column })}
                />
                <span className="font-mono text-[12.5px]">{s.column}</span>
                <SensitivityBadge value={s.sensitivity} />
                <span className="text-[12px] text-ink-500">{why(s)}</span>
              </li>
            ))}
          </ul>
          <Button variant="primary" disabled={picked.size === 0 || apply.isPending} onClick={() => apply.mutate()}>
            {c('suggest.apply', { count: picked.size })}
          </Button>
        </>
      ) : null}
    </Section>
  );
}
