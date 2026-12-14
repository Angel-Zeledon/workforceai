/** One trace: its steps as a tree and a timeline, the selected step's data, and feedback. */

import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState } from 'react';
import type { ComponentType } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import {
  ArrowLeft,
  Bot,
  Database,
  Layers,
  Lock,
  Play,
  ScrollText,
  Sparkles,
  Square,
  ThumbsDown,
  ThumbsUp,
  Trash2,
  Workflow,
  Wrench,
} from 'lucide-react';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { CodeBox } from '@/components/ui/CodeBox';
import { HelpTip } from '@/components/ui/HelpTip';
import { errorMessage } from '@/api/client';
import { localizeCode } from '@/api/errors';
import { genaiApi } from '@/api/genai';
import type { TraceDetail, TraceFeedback, TraceSpan } from '@/api/genai';
import { formatDate, formatDateTime, formatDuration, formatInteger, formatRelativeTime } from '@/i18n/format';
import { useAuthStore } from '@/state/auth';
import { barGeometry, buildSpanTree, prettyMaybeJson, score, showValue, timelineTotal, usd } from './helpers';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

const KIND_ICONS: Record<string, ComponentType<{ className?: string }>> = {
  llm: Bot,
  retrieval: Database,
  tool: Wrench,
  chain: Workflow,
  agent: Sparkles,
  embedding: Layers,
  other: Square,
};

const KNOWN_KINDS = new Set(Object.keys(KIND_ICONS));

export function KindIcon({ kind, className = 'h-3.5 w-3.5' }: { kind: string; className?: string }) {
  const Icon = KIND_ICONS[kind] ?? Square;
  return <Icon className={`shrink-0 ${className}`} aria-hidden />;
}

type TT = (key: string, options?: Record<string, unknown>) => string;

/** Lock shown on traces of an app that is limited to one project's members. */
export function RestrictedBadge({ projectId }: { projectId?: string | null }) {
  const { t } = useTranslation('genai');
  if (!projectId) return null;
  return (
    <span className="pill-neutral inline-flex items-center gap-1 text-xs font-normal" title={t('restricted.hint')}>
      <Lock className="h-3 w-3" aria-hidden />
      {t('restricted.label')}
    </span>
  );
}

export function StatusPill({ status }: { status: string }) {
  const { t } = useTranslation('genai');
  const tt = t as unknown as TT;
  const tone = status === 'error' ? 'pill-danger' : status === 'ok' ? 'pill-success' : 'pill-neutral';
  return <span className={tone}>{tt(`status.${status}`, { defaultValue: status })}</span>;
}

function useKindLabel() {
  const { t } = useTranslation('genai');
  const tt = t as unknown as TT;
  return (kind: string) => (KNOWN_KINDS.has(kind) ? tt(`spanKind.${kind}`) : kind);
}

function SpanTree({
  spans,
  totalMs,
  selected,
  onSelect,
}: {
  spans: TraceSpan[];
  totalMs: number;
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  const { t } = useTranslation('genai');
  const kindLabel = useKindLabel();
  const nodes = buildSpanTree(spans);
  const total = timelineTotal(spans, totalMs);
  return (
    <div className="space-y-1">
      <div className="hidden px-2 text-xs font-medium text-ink-500 sm:flex">
        <span className="w-2/5 shrink-0">{t('trace.stepCol')}</span>
        <span className="flex-1">
          <span className="inline-flex items-center gap-1">
            {t('trace.timelineCol')} <HelpTip id="workspace.genaiTimeline" />
          </span>
        </span>
      </div>
      <ul className="space-y-0.5" aria-label={t('trace.steps')}>
        {nodes.map(({ span, depth }) => {
          const { left, width } = barGeometry(span, total);
          const active = span.span_id === selected;
          const error = span.status === 'error';
          return (
            <li key={span.span_id}>
              <button
                type="button"
                aria-pressed={active}
                aria-label={t('trace.selectStep', { name: span.name || span.span_id })}
                onClick={() => onSelect(span.span_id)}
                className={`flex w-full flex-col gap-1 rounded-md px-2 py-1.5 text-left text-xs sm:flex-row sm:items-center sm:gap-2 ${
                  active ? 'bg-accent-50 ring-1 ring-accent-300 dark:bg-accent-950/40 dark:ring-accent-700' : 'hover:bg-ink-50 dark:hover:bg-ink-800/60'
                }`}
              >
                <span
                  className="flex min-w-0 items-center gap-1.5 sm:w-2/5 sm:shrink-0"
                  style={{ paddingLeft: `${Math.min(depth, 8) * 12}px` }}
                >
                  <KindIcon kind={span.kind} className={`h-3.5 w-3.5 ${error ? 'text-danger-600' : 'text-ink-500'}`} />
                  <span className="sr-only">{kindLabel(span.kind)}</span>
                  <span className="truncate font-medium" data-i18n-ignore>
                    {span.name || span.span_id}
                  </span>
                  <span className="ml-auto shrink-0 tabular-nums text-ink-500 sm:ml-1">{formatDuration(span.duration_ms)}</span>
                </span>
                <span className="relative block h-2.5 w-full flex-1 rounded bg-ink-100 dark:bg-ink-800" aria-hidden>
                  <span
                    className={`absolute top-0 h-full rounded ${error ? 'bg-danger-500' : span.kind === 'llm' ? 'bg-accent-500' : 'bg-ink-400 dark:bg-ink-500'}`}
                    style={{ left: `${left}%`, width: `${width}%` }}
                  />
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function Payload({ label, text }: { label: string; text: string | null }) {
  const { t } = useTranslation('genai');
  return (
    <div className="space-y-1">
      <p className="text-xs font-medium">{label}</p>
      {text ? (
        <CodeBox raw className="max-h-72 overflow-auto whitespace-pre-wrap break-words">
          {prettyMaybeJson(text)}
        </CodeBox>
      ) : (
        <p className="hint">{t('trace.empty')}</p>
      )}
    </div>
  );
}

function SpanDetail({ span }: { span: TraceSpan }) {
  const { t } = useTranslation('genai');
  const kindLabel = useKindLabel();
  const attrs = Object.entries(span.attributes ?? {});
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <KindIcon kind={span.kind} className="h-4 w-4 text-ink-500" />
        <span className="break-all font-semibold" data-i18n-ignore>
          {span.name || span.span_id}
        </span>
        <span className="pill-neutral">{kindLabel(span.kind)}</span>
        <StatusPill status={span.status} />
      </div>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-xs sm:grid-cols-3">
        <div>
          <dt className="text-ink-500">{t('trace.model')}</dt>
          <dd className="break-all font-mono" data-i18n-ignore>{span.model ?? '-'}</dd>
        </div>
        <div>
          <dt className="text-ink-500">{t('trace.duration')}</dt>
          <dd className="tabular-nums">{formatDuration(span.duration_ms)}</dd>
        </div>
        <div>
          <dt className="text-ink-500">{t('trace.tokens')}</dt>
          <dd className="tabular-nums">
            {t('table.tokensValue', { tin: formatInteger(span.tokens_in), tout: formatInteger(span.tokens_out) })}
          </dd>
        </div>
        <div>
          <dt className="text-ink-500">{t('trace.cost')}</dt>
          <dd className="tabular-nums">{usd(span.cost_usd)}</dd>
        </div>
        {span.prompt && (
          <div className="col-span-2">
            <dt className="text-ink-500">
              <span className="inline-flex items-center gap-1">
                {t('trace.prompt')} <HelpTip id="workspace.genaiPromptAttribute" />
              </span>
            </dt>
            <dd>
              <Link
                to={{ pathname: `../prompts`, search: `?prompt=${encodeURIComponent(span.prompt.prompt_id)}` }}
                relative="path"
                className="inline-flex items-center gap-1 font-mono text-accent-700 hover:underline dark:text-accent-300"
                aria-label={t('trace.openPrompt', { name: `${span.prompt.name}@${span.prompt.version}` })}
              >
                <ScrollText className="h-3.5 w-3.5" aria-hidden />
                <span data-i18n-ignore>
                  {span.prompt.name}@{span.prompt.version}
                </span>
              </Link>
            </dd>
          </div>
        )}
      </dl>
      {span.status_message && (
        <div className="rounded-lg border border-danger-200 bg-danger-50 p-2 text-xs text-danger-800 dark:border-danger-900 dark:bg-danger-500/10 dark:text-danger-300">
          <span className="font-medium">{t('trace.statusMessage')}: </span>
          <span className="whitespace-pre-wrap break-words" data-i18n-ignore>
            {span.status_message}
          </span>
        </div>
      )}
      <Payload label={t('trace.input')} text={span.input} />
      <Payload label={t('trace.output')} text={span.output} />
      {attrs.length > 0 && (
        <div className="space-y-1">
          <p className="text-xs font-medium">{t('trace.attributes')}</p>
          <div className="max-h-64 overflow-auto rounded-lg border border-ink-200 dark:border-ink-800">
            <table className="w-full text-left text-xs">
              <thead className="sticky top-0 bg-ink-50 dark:bg-ink-900">
                <tr>
                  <th scope="col" className="px-2 py-1.5 font-medium">{t('trace.attrKey')}</th>
                  <th scope="col" className="px-2 py-1.5 font-medium">{t('trace.attrValue')}</th>
                </tr>
              </thead>
              <tbody data-i18n-ignore>
                {attrs.map(([k, v]) => (
                  <tr key={k} className="border-t border-ink-100 align-top dark:border-ink-800">
                    <td className="break-all px-2 py-1 font-mono">{k}</td>
                    <td className="whitespace-pre-wrap break-all px-2 py-1 font-mono">{showValue(v)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      {span.events.length > 0 && (
        <div className="space-y-1">
          <p className="text-xs font-medium">{t('trace.events')}</p>
          <ul className="space-y-1 text-xs" data-i18n-ignore>
            {span.events.map((e, i) => (
              <li key={i} className="card-tight space-y-0.5">
                <p className={`font-mono font-medium ${e.name === 'exception' ? 'text-danger-700 dark:text-danger-400' : ''}`}>{e.name}</p>
                {Object.entries(e.attributes ?? {}).map(([k, v]) => (
                  <p key={k} className="whitespace-pre-wrap break-all font-mono text-ink-600 dark:text-ink-300">
                    {k}: {showValue(v)}
                  </p>
                ))}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

const STORED_VERDICT_LABELS = new Set(['no_answer', 'judge_invalid']);

function FeedbackItem({
  f,
  canDelete,
  onDelete,
  pending,
}: {
  f: TraceFeedback;
  canDelete: boolean;
  onDelete: () => void;
  pending: boolean;
}) {
  const { t } = useTranslation('genai');
  const tt = t as unknown as TT;
  const when = formatRelativeTime(f.created_at);
  const judge = f.source === 'judge';
  const verdictError =
    judge && f.score == null && f.label
      ? STORED_VERDICT_LABELS.has(f.label)
        ? tt(`feedback.verdictLabel.${f.label}`)
        : (localizeCode(f.label, null, f.label) ?? f.label)
      : null;
  return (
    <li className="card-tight space-y-1 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        {judge ? (
          <>
            <span className="pill-accent">{f.score != null ? t('feedback.score', { score: score(f.score) }) : t('feedback.noScore')}</span>
            {f.online_rule_id && <span className="pill-neutral">{t('feedback.online')}</span>}
            <span className="text-xs text-ink-500">
              {t('feedback.judgeBy', { name: f.judge_name ?? '-', when })}
            </span>
          </>
        ) : (
          <>
            {f.thumb === 1 && <ThumbsUp role="img" className="h-4 w-4 text-success-600" aria-label={t('feedback.up')} />}
            {f.thumb === -1 && <ThumbsDown role="img" className="h-4 w-4 text-danger-600" aria-label={t('feedback.down')} />}
            {f.label && (
              <span className="pill-neutral" data-i18n-ignore>
                {f.label}
              </span>
            )}
            <span className="text-xs text-ink-500">
              {t('feedback.by', { name: f.created_by_name ?? t('feedback.someone'), when })}
            </span>
          </>
        )}
        {canDelete && (
          <button
            type="button"
            className="btn-ghost ml-auto p-1 text-ink-500 hover:text-danger-700"
            aria-label={t('feedback.delete')}
            disabled={pending}
            onClick={onDelete}
          >
            <Trash2 className="h-3.5 w-3.5" aria-hidden />
          </button>
        )}
      </div>
      {verdictError && <p className="text-xs text-warn-700 dark:text-warn-400">{verdictError}</p>}
      {judge && f.reason && (
        <p className="whitespace-pre-wrap break-words text-xs" data-i18n-ignore>
          {f.reason}
        </p>
      )}
      {!judge && f.comment && (
        <p className="whitespace-pre-wrap break-words text-xs" data-i18n-ignore>
          {f.comment}
        </p>
      )}
      {f.expected && (
        <div className="text-xs">
          <p className="font-medium">{t('feedback.shouldAnswer')}</p>
          <p className="whitespace-pre-wrap break-words text-ink-700 dark:text-ink-300" data-i18n-ignore>
            {f.expected}
          </p>
        </div>
      )}
    </li>
  );
}

function FeedbackSection({
  trace,
  canWrite,
  isAdmin,
}: {
  trace: TraceDetail;
  canWrite: boolean;
  isAdmin: boolean;
}) {
  const { t } = useTranslation('genai');
  const qc = useQueryClient();
  const me = useAuthStore((s) => s.user);
  const [thumb, setThumb] = useState<1 | -1 | null>(null);
  const [label, setLabel] = useState('');
  const [comment, setComment] = useState('');
  const [expected, setExpected] = useState('');
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['genai-trace', trace.id] });
    void qc.invalidateQueries({ queryKey: ['genai-traces', trace.workspace_id] });
  };
  const add = useMutation({
    mutationFn: () =>
      genaiApi.addFeedback(trace.id, {
        ...(thumb ? { thumb } : {}),
        ...(label.trim() ? { label: label.trim() } : {}),
        ...(comment.trim() ? { comment: comment.trim() } : {}),
        ...(expected.trim() ? { expected: expected.trim() } : {}),
      }),
    onSuccess: () => {
      setThumb(null);
      setLabel('');
      setComment('');
      setExpected('');
      refresh();
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => genaiApi.deleteFeedback(id),
    onSuccess: refresh,
  });
  const something = thumb !== null || label.trim() !== '' || comment.trim() !== '' || expected.trim() !== '';
  return (
    <section aria-labelledby="genai-feedback-h" className="card space-y-3">
      <div>
        <h3 id="genai-feedback-h" className="text-sm font-semibold">
          {t('feedback.title')}
        </h3>
        <p className="hint">{t('feedback.intro')}</p>
      </div>
      {canWrite && (
        <form
          className="space-y-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (something) add.mutate();
          }}
        >
          <div className="flex gap-2">
            <button
              type="button"
              className={`btn-secondary ${thumb === 1 ? 'ring-2 ring-success-500' : ''}`}
              aria-pressed={thumb === 1}
              onClick={() => setThumb(thumb === 1 ? null : 1)}
            >
              <ThumbsUp className="mr-1 inline h-4 w-4 text-success-600" aria-hidden />
              {t('feedback.up')}
            </button>
            <button
              type="button"
              className={`btn-secondary ${thumb === -1 ? 'ring-2 ring-danger-500' : ''}`}
              aria-pressed={thumb === -1}
              onClick={() => setThumb(thumb === -1 ? null : -1)}
            >
              <ThumbsDown className="mr-1 inline h-4 w-4 text-danger-600" aria-hidden />
              {t('feedback.down')}
            </button>
          </div>
          <HelpLabel help="deploy.trcFeedback" label={t('feedback.label')} className="block text-xs">
            <input
              className="input mt-1 w-full"
              value={label}
              maxLength={60}
              placeholder={t('feedback.labelPlaceholder')}
              onChange={(e) => setLabel(e.target.value)}
            />
          </HelpLabel>
          <HelpLabel help="workspace.fbComment" label={t('feedback.comment')} className="block text-xs">
            <textarea className="input mt-1 w-full" rows={2} maxLength={2000} value={comment} onChange={(e) => setComment(e.target.value)} />
          </HelpLabel>
          <HelpLabel help="workspace.genaiExpected" label={<span className="inline-flex items-center gap-1">
              {t('feedback.expected')} 
            </span>} className="block text-xs">
<textarea className="input mt-1 w-full" rows={3} maxLength={20000} value={expected} onChange={(e) => setExpected(e.target.value)} />
</HelpLabel>
          <button type="submit" className="btn-primary" disabled={!something || add.isPending}>
            {t('feedback.save')}
          </button>
          {add.isError && (
            <p role="alert" className="error">
              {errorMessage(add.error)}
            </p>
          )}
        </form>
      )}
      {remove.isError && (
        <p role="alert" className="error">
          {errorMessage(remove.error)}
        </p>
      )}
      {trace.feedback.length === 0 ? (
        <p className="hint">{t('feedback.empty')}</p>
      ) : (
        <ul className="space-y-2">
          {trace.feedback.map((f) => (
            <FeedbackItem
              key={f.id}
              f={f}
              canDelete={canWrite && (isAdmin || (!!me && f.created_by === me.id))}
              pending={remove.isPending}
              onDelete={() => remove.mutate(f.id)}
            />
          ))}
        </ul>
      )}
    </section>
  );
}

export interface TraceDetailViewProps {
  traceId: string;
  canWrite: boolean;
  isAdmin: boolean;
  onBack: () => void;
}

export function TraceDetailView({ traceId, canWrite, isAdmin, onBack }: TraceDetailViewProps) {
  const { t } = useTranslation('genai');
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ['genai-trace', traceId], queryFn: () => genaiApi.trace(traceId) });
  const [selected, setSelected] = useState<string | null>(null);
  const [removing, setRemoving] = useState(false);
  const remove = useMutation({
    mutationFn: () => genaiApi.deleteTrace(traceId),
    onSuccess: () => {
      setRemoving(false);
      void qc.invalidateQueries({ queryKey: ['genai-traces'] });
      qc.removeQueries({ queryKey: ['genai-trace', traceId] });
      onBack();
    },
  });

  const back = (
    <button type="button" className="btn-ghost text-sm" onClick={onBack}>
      <ArrowLeft className="mr-1 inline h-4 w-4" aria-hidden />
      {t('trace.back')}
    </button>
  );
  if (q.isError) {
    return (
      <div className="space-y-3">
        {back}
        <div className="card space-y-3" role="alert">
          <ErrorBanner error={q.error} />
          <button type="button" className="btn-secondary" onClick={() => void q.refetch()}>
            {t('actions.retry')}
          </button>
        </div>
      </div>
    );
  }
  const tr = q.data;
  if (!tr) {
    return (
      <div className="space-y-3">
        {back}
        <p className="hint">{t('traces.loading')}</p>
      </div>
    );
  }
  const ordered = buildSpanTree(tr.spans);
  const current = tr.spans.find((s) => s.span_id === selected) ?? ordered[0]?.span ?? null;

  return (
    <div className="space-y-5">
      {back}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <h2 className="flex flex-wrap items-center gap-2 text-lg font-semibold">
            <span className="break-all" data-i18n-ignore>
              {tr.name || tr.trace_id}
            </span>
            <StatusPill status={tr.status} />
            <RestrictedBadge projectId={tr.project_id} />
          </h2>
          <dl className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-600 dark:text-ink-300">
            <div className="flex gap-1">
              <dt>{t('trace.started')}</dt>
              <dd>{formatDateTime(tr.started_at)}</dd>
            </div>
            <div className="flex gap-1">
              <dt>{t('trace.duration')}</dt>
              <dd className="tabular-nums">{formatDuration(tr.duration_ms)}</dd>
            </div>
            <div className="flex gap-1">
              <dt>{t('trace.tokens')}</dt>
              <dd className="tabular-nums">
                {t('table.tokensValue', { tin: formatInteger(tr.tokens_in), tout: formatInteger(tr.tokens_out) })}
              </dd>
            </div>
            <div className="flex gap-1">
              <dt>{t('trace.cost')}</dt>
              <dd className="tabular-nums">{usd(tr.cost_usd)}</dd>
            </div>
            {tr.service && (
              <div className="flex gap-1">
                <dt>{t('trace.service')}</dt>
                <dd data-i18n-ignore>{tr.service}</dd>
              </div>
            )}
            {tr.session_id && (
              <div className="flex gap-1">
                <dt>{t('trace.session')}</dt>
                <dd className="break-all" data-i18n-ignore>{tr.session_id}</dd>
              </div>
            )}
            {tr.user_label && (
              <div className="flex gap-1">
                <dt>{t('trace.user')}</dt>
                <dd className="break-all" data-i18n-ignore>{tr.user_label}</dd>
              </div>
            )}
            <div className="flex gap-1">
              <dt>{t('trace.traceId')}</dt>
              <dd className="break-all font-mono" data-i18n-ignore>{tr.trace_id}</dd>
            </div>
          </dl>
          {tr.expires_at && (
            <p className="text-xs text-ink-500">
              {t('trace.expires', { date: formatDate(tr.expires_at, 'date') })} <HelpTip id="workspace.genaiRetention" />
            </p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {canWrite && (
            <Link
              to={`/workspaces/${tr.workspace_id}/rag?tab=playground&trace=${encodeURIComponent(tr.id)}`}
              className="btn-ghost text-sm"
            >
              <Play className="mr-1 inline h-4 w-4" aria-hidden />
              {t('trace.openPlayground')}
            </Link>
          )}
          {canWrite && (
            <button type="button" className="btn-ghost text-danger-700 dark:text-danger-400" onClick={() => setRemoving(true)}>
              <Trash2 className="mr-1 inline h-4 w-4" aria-hidden />
              {t('trace.delete')}
            </button>
          )}
        </div>
      </div>

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <section aria-labelledby="genai-steps-h" className="card space-y-2">
          <h3 id="genai-steps-h" className="text-sm font-semibold">
            {t('trace.steps')} <HelpTip id="workspace.genaiSpan" />
          </h3>
          {tr.spans.length === 0 ? (
            <p className="hint">{t('trace.noSpans')}</p>
          ) : (
            <SpanTree spans={tr.spans} totalMs={tr.duration_ms} selected={current?.span_id ?? null} onSelect={setSelected} />
          )}
        </section>
        <section aria-labelledby="genai-span-h" className="card space-y-2">
          <h3 id="genai-span-h" className="text-sm font-semibold">
            {t('trace.spanTitle')}
          </h3>
          {current ? <SpanDetail span={current} /> : <p className="hint">{t('trace.noSpans')}</p>}
        </section>
      </div>

      <FeedbackSection trace={tr} canWrite={canWrite} isAdmin={isAdmin} />

      <ConfirmDialog
        open={removing}
        title={t('trace.deleteTitle')}
        body={t('trace.deleteBody')}
        confirmLabel={t('trace.delete')}
        pending={remove.isPending}
        error={remove.error ? errorMessage(remove.error) : undefined}
        onConfirm={() => remove.mutate()}
        onClose={() => {
          setRemoving(false);
          remove.reset();
        }}
      />
    </div>
  );
}
