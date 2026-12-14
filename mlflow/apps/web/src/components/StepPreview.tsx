/**
 * Before / after of one step on a sample of the data, from the server's
 * preview endpoint (nothing is saved). Refreshes shortly after the last
 * change; an older server or an unreadable source is said in words.
 */

import { useEffect, useState, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { CircleAlert, Info, Loader2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import type { PipelineSpecStep, PipelineStepPreviewResponse } from '@/api/types';
import { formatDecimal, formatInteger } from '@/i18n/format';

export type PreviewFn = (
  steps: PipelineSpecStep[],
  stepId: string,
) => Promise<PipelineStepPreviewResponse>;

const DEBOUNCE_MS = 450;

export interface StepPreviewProps {
  /** Missing when there is no data source. */
  onPreview?: PreviewFn;
  /** The steps to run, the previewed one included and turned on. */
  steps: PipelineSpecStep[];
  stepId: string;
  /** False while the settings are incomplete: nothing is sent. */
  ready: boolean;
  /** Every answer, so the caller can learn new column names or a rejection. */
  onResult?: (result: PipelineStepPreviewResponse) => void;
}

export function StepPreview({ onPreview, steps, stepId, ready, onResult }: StepPreviewProps) {
  const { t } = useTranslation('studio');
  // Only what can change the answer: the step and those before it.
  const upTo = steps.slice(0, steps.findIndex((s) => s.id === stepId) + 1);
  const key = JSON.stringify(upTo);
  const [settled, setSettled] = useState(key);
  useEffect(() => {
    if (settled === key) return;
    const timer = setTimeout(() => setSettled(key), DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [key, settled]);

  const query = useQuery({
    queryKey: ['pipeline-step-preview', stepId, settled],
    queryFn: () => onPreview!(JSON.parse(settled) as PipelineSpecStep[], stepId),
    enabled: !!onPreview && ready && upTo.length > 0 && settled === key,
    retry: false,
    staleTime: 60_000,
    placeholderData: (prev) => prev,
  });
  const { data, error } = query;
  const fresh = data !== undefined && !query.isPlaceholderData;
  useEffect(() => {
    if (fresh && data) onResult?.(data);
    // `onResult` is a notification; only a new answer should call it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, fresh]);

  const loading = query.isFetching || (ready && !!onPreview && settled !== key);
  let body: ReactNode;
  if (!onPreview || data?.status === 'unavailable') {
    body = <Note tone="info">{t('stepForm.preview.unavailable')}</Note>;
  } else if (!ready) {
    body = (
      <p className="text-[13px] text-ink-500 dark:text-ink-400">{t('stepForm.preview.waiting')}</p>
    );
  } else if (loading && !data) {
    body = (
      <p
        className="flex items-center gap-2 text-[13px] text-ink-600 dark:text-ink-300"
        role="status"
      >
        <Loader2 size={14} className="animate-spin" aria-hidden />
        {t('stepForm.preview.loading')}
      </p>
    );
  } else if (error && statusOf(error) === 404) {
    body = <Note tone="info">{t('stepForm.preview.unsupported')}</Note>;
  } else if (error) {
    body = (
      <Note tone="warn">
        {t('stepForm.preview.failed')} {errorMessage(error)}
        <button
          type="button"
          onClick={() => void query.refetch()}
          className="ml-2 font-medium underline underline-offset-2"
        >
          {t('stepForm.preview.retry')}
        </button>
      </Note>
    );
  } else if (data?.status === 'invalid') {
    body = (
      <Note tone="danger">
        <span className="font-medium">{t('stepForm.preview.invalid')}</span> {data.error?.message}
      </Note>
    );
  } else if (data) {
    body = <PreviewResult data={data} />;
  }
  return (
    <div
      role="group"
      aria-label={t('stepForm.preview.aria')}
      aria-busy={loading || undefined}
      className={`transition-opacity ${loading && data ? 'opacity-60' : ''}`}
    >
      {body}
    </div>
  );
}

function PreviewResult({ data }: { data: PipelineStepPreviewResponse }) {
  const { t } = useTranslation('studio');
  const changed = data.added_columns.length > 0 || data.removed_columns.length > 0;
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <SampleTable label={t('stepForm.preview.before')} sample={data.before} />
        <SampleTable
          label={t('stepForm.preview.after')}
          sample={data.after}
          highlight={data.added_columns}
        />
      </div>
      {changed && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <ColumnChips
            title={t('stepForm.preview.newColumns', { count: data.added_columns.length })}
            items={data.added_columns}
            tone="added"
          />
          <ColumnChips
            title={t('stepForm.preview.removedColumns', { count: data.removed_columns.length })}
            items={data.removed_columns}
            tone="removed"
          />
        </div>
      )}
      <p className="text-[12px] text-ink-500 dark:text-ink-400">
        {t('stepForm.preview.sampleRows', {
          count: data.sample_rows,
          formatted: formatInteger(data.sample_rows),
        })}
        {changed ? null : <> {t('stepForm.preview.noColumnChange')}</>}
      </p>
    </div>
  );
}

function statusOf(err: unknown): number | undefined {
  return (err as { response?: { status?: number } } | null)?.response?.status;
}

export function Note({
  tone,
  children,
}: {
  tone: 'info' | 'warn' | 'danger';
  children: ReactNode;
}) {
  const cls = {
    info: 'border-accent-200 bg-accent-50/60 text-ink-700 dark:border-accent-900 dark:bg-accent-950/30 dark:text-ink-200',
    warn: 'border-warn-200 bg-warn-50 text-warn-800 dark:border-warn-500/30 dark:bg-warn-500/10 dark:text-warn-300',
    danger:
      'border-danger-200 bg-danger-50 text-danger-700 dark:border-danger-500/30 dark:bg-danger-500/10 dark:text-danger-300',
  }[tone];
  const Icon = tone === 'info' ? Info : CircleAlert;
  return (
    <div
      role={tone === 'danger' ? 'alert' : undefined}
      className={`flex items-start gap-2 rounded-[9px] border px-3 py-2 text-[12.5px] ${cls}`}
    >
      <Icon size={14} className="mt-0.5 shrink-0" aria-hidden />
      <p className="min-w-0 break-words">{children}</p>
    </div>
  );
}

function formatCell(v: unknown, empty: string): ReactNode {
  if (v === null || v === undefined) {
    return <span className="italic text-ink-500 dark:text-ink-400">{empty}</span>;
  }
  if (typeof v === 'number') return formatDecimal(v, 4);
  return String(v);
}

function SampleTable({
  label,
  sample,
  highlight = [],
}: {
  label: string;
  sample: PipelineStepPreviewResponse['before'];
  highlight?: string[];
}) {
  const { t } = useTranslation('studio');
  return (
    <figure className="min-w-0 overflow-hidden rounded-[10px] border border-[#ececef] bg-white dark:border-ink-800 dark:bg-ink-900">
      <figcaption className="border-b border-[#ececef] bg-ink-50 px-3 py-1.5 text-[12px] font-medium text-ink-600 dark:border-ink-800 dark:bg-ink-950/40 dark:text-ink-300">
        {label}
      </figcaption>
      {sample.columns.length === 0 || sample.rows.length === 0 ? (
        <p className="px-3 py-3 text-[12px] text-ink-500 dark:text-ink-400">
          {t('stepForm.preview.empty')}
        </p>
      ) : (
        // Sideways overflow only: a vertical wheel still scrolls the page.
        <div className="overflow-x-auto">
          <table
            className="w-full text-[12px] tabular-nums"
            aria-label={t('stepForm.preview.tableAria', { label })}
          >
            <thead>
              <tr>
                {sample.columns.map((c) => (
                  <th
                    key={c}
                    scope="col"
                    className={`whitespace-nowrap px-3 py-1 text-left font-mono font-medium ${
                      highlight.includes(c)
                        ? 'text-success-700 dark:text-success-400'
                        : 'text-ink-700 dark:text-ink-200'
                    }`}
                  >
                    {c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-ink-100 dark:divide-ink-800">
              {sample.rows.map((row, i) => (
                <tr key={i}>
                  {row.map((v, j) => (
                    <td
                      key={j}
                      className="whitespace-nowrap px-3 py-1 font-mono text-ink-800 dark:text-ink-100"
                    >
                      {formatCell(v, t('stepForm.preview.nullValue'))}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </figure>
  );
}

function ColumnChips({
  title,
  items,
  tone,
}: {
  title: string;
  items: string[];
  tone: 'added' | 'removed';
}) {
  if (items.length === 0) return null;
  const cls =
    tone === 'added'
      ? 'bg-success-50 text-success-700 dark:bg-success-500/15 dark:text-success-400'
      : 'bg-ink-100 text-ink-600 line-through dark:bg-ink-800 dark:text-ink-300';
  return (
    <div>
      <p className="mb-1 text-[12px] font-medium text-ink-700 dark:text-ink-200">{title}</p>
      <ul className="flex flex-wrap gap-1">
        {items.map((c) => (
          <li key={c} className={`rounded-[6px] px-1.5 py-0.5 font-mono text-[11px] ${cls}`}>
            {c}
          </li>
        ))}
      </ul>
    </div>
  );
}
