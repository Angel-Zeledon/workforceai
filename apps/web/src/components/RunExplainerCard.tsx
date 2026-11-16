/**
 * Inline "Explain this run" card for the RunDetail screen.
 *
 * Deliberately a *card*, not a modal — the explanation is long-form prose
 * that sits alongside the leaderboard rather than covering it. Users open
 * it by clicking the button; the LLM call only fires on demand so we
 * don't run (and bill) every run view.
 *
 * Only rendered on terminal-state runs (succeeded / failed / cancelled);
 * the parent screen guards that.
 */

import { useMutation } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Sparkles } from 'lucide-react';
import { llmApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { formatInteger } from '@/i18n/format';

export interface RunExplainerCardProps {
  runId: string;
}

export function RunExplainerCard({ runId }: RunExplainerCardProps) {
  const { t } = useTranslation('runs');
  const explain = useMutation({
    mutationFn: () => llmApi.explainRun({ run_id: runId }),
  });

  const advice = explain.data?.response_json;
  const nextActions =
    (advice?.suggested_config_json?.next_actions as string[] | undefined) ?? [];

  return (
    <section className="card space-y-4">
      <header className="flex items-start justify-between gap-4">
        <div>
          <h2 className="flex items-center gap-1.5 text-sm font-medium text-ink-900 dark:text-ink-50">
            <Sparkles className="h-4 w-4 text-accent-600 dark:text-accent-400" aria-hidden />
            {t('runExplainer.title')}
          </h2>
          <p className="hint mt-1">{t('runExplainer.hint')}</p>
        </div>
        <button
          className="btn-secondary shrink-0"
          onClick={() => explain.mutate()}
          disabled={explain.isPending}
        >
          {explain.isPending
            ? t('runExplainer.submitting')
            : advice
              ? t('runExplainer.resubmit')
              : t('runExplainer.submit')}
        </button>
      </header>

      {explain.error && <p className="error">{errorMessage(explain.error)}</p>}

      {advice && (
        <div className="space-y-4 border-t border-ink-200 pt-4">
          {advice.suggested_action && (
            <div>
              <h3 className="text-xs uppercase tracking-wider text-ink-500 dark:text-ink-400 mb-1">
                {t('runExplainer.nextStep')}
              </h3>
              <p className="text-ink-900 dark:text-ink-50">{advice.suggested_action}</p>
            </div>
          )}

          {advice.reasoning_summary && (
            <div>
              <h3 className="text-xs uppercase tracking-wider text-ink-500 dark:text-ink-400 mb-1">
                {t('runExplainer.whatHappened')}
              </h3>
              <p className="text-sm text-ink-600 whitespace-pre-wrap">
                {advice.reasoning_summary}
              </p>
            </div>
          )}

          {nextActions.length > 0 && (
            <div>
              <h3 className="text-xs uppercase tracking-wider text-ink-500 dark:text-ink-400 mb-1">
                {t('runExplainer.ideas')}
              </h3>
              <ul className="text-sm text-ink-600 list-disc list-inside space-y-1">
                {nextActions.map((a) => (
                  <li key={a}>
                    <code className="font-mono text-xs text-ink-900 dark:text-ink-50">{a}</code>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {advice.risk_flags.length > 0 && (
            <div>
              <h3 className="text-xs uppercase tracking-wider text-ink-500 dark:text-ink-400 mb-1">
                {t('runExplainer.flags')}
              </h3>
              <div className="flex flex-wrap gap-1">
                {advice.risk_flags.map((r) => (
                  <span key={r} className="kbd text-warn-500 border-warn-500/50">
                    {r}
                  </span>
                ))}
              </div>
            </div>
          )}

          {explain.data && (
            <p className="hint">
              {explain.data.provider} · {explain.data.model_name} ·{' '}
              {t('advisor.latency', { ms: formatInteger(explain.data.latency_ms) })}
            </p>
          )}
        </div>
      )}
    </section>
  );
}
