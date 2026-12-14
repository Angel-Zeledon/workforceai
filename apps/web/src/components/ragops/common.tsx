/** Small shared pieces of the RAG and agents area: field layout, error line, run polling and progress. */
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { errorMessage } from '@/api/client';
import { localizeCode } from '@/api/errors';
import { ragopsApi, runActive } from '@/api/ragops';
import type { RagRun } from '@/api/ragops';
import { HelpTip } from '@/components/ui/HelpTip';
import type { HelpId } from '@/components/ui/HelpTip';
import { formatInteger } from '@/i18n/format';

export type TT = (key: string, options?: Record<string, unknown>) => string;

/** `t` for the ragops namespace without compile-time key checks (keys are checked by the catalogue tests). */
// eslint-disable-next-line react-refresh/only-export-components
export function useT(): TT {
  const { t } = useTranslation('ragops');
  return t as unknown as TT;
}

export const inputCls =
  'w-full rounded-md border border-ink-300 bg-white px-2.5 py-1.5 text-[13px] text-ink-900 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 disabled:opacity-50 dark:border-ink-600 dark:bg-ink-900 dark:text-ink-50';

export function Field({
  label,
  htmlFor,
  help,
  hint,
  children,
}: {
  label: string;
  htmlFor?: string;
  help?: HelpId;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <div className="space-y-1">
      <div className="flex items-center gap-1.5">
        <label htmlFor={htmlFor} className="text-[12.5px] font-medium text-ink-800 dark:text-ink-100">
          {label}
        </label>
        {help ? <HelpTip id={help} /> : null}
      </div>
      {children}
      {hint ? <p className="text-[11.5px] text-ink-500 dark:text-ink-400">{hint}</p> : null}
    </div>
  );
}

export function ErrorLine({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <p role="alert" className="text-[13px] text-red-600 dark:text-red-400">
      {errorMessage(error)}
    </p>
  );
}

/** A stored `error_code` of a run as a sentence. */
// eslint-disable-next-line react-refresh/only-export-components
export function codeText(code: string | null | undefined): string | null {
  return code ? (localizeCode(code, null, code) ?? code) : null;
}

/** Polls a run every 2 s while it is queued or running. */
// eslint-disable-next-line react-refresh/only-export-components
export function useRun<R = Record<string, unknown>>(runId: string | null | undefined) {
  return useQuery({
    queryKey: ['ragops', 'run', runId],
    queryFn: () => ragopsApi.run<R>(runId as string),
    enabled: !!runId,
    refetchInterval: (q) => (runActive(q.state.data) ? 2000 : false),
  });
}

export function RunBanner({ run, onCancel }: { run: RagRun<object>; onCancel?: () => void }) {
  const tt = useT();
  const { done, failed, total } = run.progress;
  const tone =
    run.status === 'succeeded'
      ? 'pill-success'
      : run.status === 'failed' || run.status === 'cancelled'
        ? 'pill-danger'
        : run.status === 'partial'
          ? 'pill-warn'
          : 'pill-neutral';
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-md border border-ink-200 px-3 py-2 text-[12.5px] dark:border-ink-700">
      <span className={tone}>{tt(`run.status.${run.status}`)}</span>
      <span>{tt('run.progress', { done: formatInteger(done), total: formatInteger(total) })}</span>
      {failed > 0 ? <span>{tt('run.failed', { count: failed })}</span> : null}
      {run.budget_usd > 0 ? (
        <span>{tt('run.spent', { spent: run.spent_usd.toFixed(4), budget: run.budget_usd.toFixed(2) })}</span>
      ) : null}
      {run.error_code ? <span className="text-red-600 dark:text-red-400">{codeText(run.error_code)}</span> : null}
      {runActive(run) && onCancel ? (
        <button type="button" className="ml-auto text-accent-700 underline dark:text-accent-300" onClick={onCancel}>
          {tt('run.cancel')}
        </button>
      ) : null}
    </div>
  );
}

// eslint-disable-next-line react-refresh/only-export-components
export const fmtMetric = (v: number | null | undefined) => (v == null ? '—' : v.toFixed(3));
