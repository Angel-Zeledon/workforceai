/**
 * "Ask your data": ask in plain words, or build the question yourself.
 *
 * The server turns a question into a query plan, checks it against the real
 * columns and runs it; the answer is a small table, a chart and one sentence
 * written from that result. "How this was computed" lists the plan. Without
 * an AI model only the guided builder is offered; it sends the same plans.
 */
import { playCue } from '@/lib/sounds';
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { BookOpen, ChevronRight, Send, Sparkles, Trash2, TriangleAlert, Wrench } from 'lucide-react';
import { askDataApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { AskChartType, AskColumn, AskFn, AskMetricInfo, AskSchema, AskTurn } from '@/api/askTypes';
import { PlotlyFigure } from '@/components/PlotlyFigure';
import { AskDataScienceButton } from '@/components/requests/AskDataScienceButton';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { Card } from '@/components/ui/Card';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { formatInteger, formatNumber } from '@/i18n/format';
import {
  EMPTY_BUILDER,
  MAX_BUILDER_FILTERS,
  builderToPlan,
  builderUsable,
  defaultOp,
  emptyFilter,
  opNeedsValue,
  planSteps,
  planToBuilder,
  type BuilderFilter,
  type BuilderState,
  type Translate,
} from './askData.helpers';

const TABLE_ROWS = 10;
const BINS = ['bins:3', 'bins:5', 'bins:10'];

export interface AskDataPanelProps {
  dataSourceId: string;
}

export function AskDataPanel({ dataSourceId }: AskDataPanelProps) {
  const { t } = useTranslation('data');
  const qc = useQueryClient();
  const { wsId } = useParams<{ wsId: string }>();
  const [question, setQuestion] = useState('');
  const [builder, setBuilder] = useState<BuilderState>(EMPTY_BUILDER);
  const [builderOpen, setBuilderOpen] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);
  const endRef = useRef<HTMLDivElement | null>(null);

  const schema = useQuery({
    queryKey: ['ask-schema', dataSourceId],
    queryFn: () => askDataApi.schema(dataSourceId),
    staleTime: 60_000,
    retry: false,
  });
  const turns = useQuery({
    queryKey: ['ask-turns', dataSourceId],
    queryFn: () => askDataApi.turns(dataSourceId),
    retry: false,
  });
  const refresh = () => qc.invalidateQueries({ queryKey: ['ask-turns', dataSourceId] });

  const ask = useMutation({
    mutationFn: (q: string) => askDataApi.ask(dataSourceId, q),
    onSuccess: () => {
      setQuestion('');
      void refresh();
      playCue('message', { longJob: true });
    },
  });
  const run = useMutation({
    mutationFn: (plan: unknown) => askDataApi.run(dataSourceId, plan),
    onSuccess: () => void refresh(),
  });
  const remove = useMutation({
    mutationFn: (id: string) => askDataApi.removeTurn(dataSourceId, id),
    onSuccess: () => void refresh(),
  });
  const clear = useMutation({
    mutationFn: () => askDataApi.clear(dataSourceId),
    onSuccess: () => {
      setConfirmClear(false);
      void refresh();
    },
  });

  const list = turns.data ?? [];
  useEffect(() => {
    if (list.length && typeof endRef.current?.scrollIntoView === 'function') {
      endRef.current.scrollIntoView({ block: 'nearest' });
    }
  }, [list.length]);

  if (schema.isPending) {
    return (
      <Card>
        <p className="text-sm text-ink-500">{t('ask.loading')}</p>
      </Card>
    );
  }
  if (schema.error || !schema.data) {
    return (
      <Card>
        <p role="alert" className="text-sm text-red-600 dark:text-red-400">
          {errorMessage(schema.error)}
        </p>
        <button type="button" className="btn-secondary mt-2" onClick={() => void schema.refetch()}>
          {t('datasets.retry')}
        </button>
      </Card>
    );
  }
  const s = schema.data;
  const busy = ask.isPending || run.isPending;
  const examples = [t('ask.examples.one'), t('ask.examples.two'), t('ask.examples.three')];

  const submit = () => {
    const q = question.trim();
    if (q && !busy) ask.mutate(q);
  };

  return (
    <div className="space-y-4">
      <Card
        header={
          <>
            <Sparkles className="h-4 w-4 text-accent-600 dark:text-accent-400" aria-hidden />
            <span className="inline-flex items-center gap-1">
              {t('ask.title')}
              <HelpTip id="data.askPlan" />
            </span>
            {list.length > 0 && (
              <button
                type="button"
                className="btn-ghost ml-auto !px-2 !py-1 text-xs"
                onClick={() => setConfirmClear(true)}
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden />
                {t('ask.clear')}
              </button>
            )}
          </>
        }
      >
        <p className="hint mb-3">{t('ask.hint', { rows: formatInteger(s.rows) })}</p>
        {wsId && (s.semantic_models?.length ?? 0) > 0 ? (
          <p className="mb-3 flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px]" data-testid="ask-through-model">
            <span className="inline-flex items-center gap-1 font-medium">
              {t('ask.throughModel')}
              <HelpTip id="bisem.askThroughModel" />
            </span>
            {s.semantic_models!.map((m) => (
              <Link key={m.id} className="text-accent-700 hover:underline dark:text-accent-300" to={`/workspaces/${wsId}/semantic-models?model=${encodeURIComponent(m.id)}`}>
                {m.name}
              </Link>
            ))}
          </p>
        ) : null}
        {s.truncated && (
          <p className="mb-3 text-xs text-amber-700 dark:text-amber-300">
            {t('ask.truncated', { rows: formatInteger(s.limits.max_rows_read) })}
          </p>
        )}

        {s.llm_available ? (
          <form
            className="space-y-2"
            onSubmit={(e) => {
              e.preventDefault();
              submit();
            }}
          >
            <label htmlFor="ask-question" className="sr-only">
              {t('ask.questionLabel')}
            </label>
            <div className="flex gap-2">
              <input
                id="ask-question"
                className="input"
                value={question}
                maxLength={s.limits.max_question_chars}
                placeholder={t('ask.placeholder')}
                onChange={(e) => setQuestion(e.target.value)}
                disabled={busy}
              />
              <button type="submit" className="btn-primary shrink-0" disabled={busy || !question.trim()}>
                <Send className="h-4 w-4" aria-hidden />
                {ask.isPending ? t('ask.asking') : t('ask.submit')}
              </button>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {examples.map((ex) => (
                <button
                  key={ex}
                  type="button"
                  className="rounded-full border border-ink-200 px-2.5 py-1 text-xs text-ink-600 hover:bg-ink-50 dark:border-ink-700 dark:text-ink-300 dark:hover:bg-ink-800"
                  onClick={() => setQuestion(ex)}
                >
                  {ex}
                </button>
              ))}
            </div>
            <p className="hint">{t('ask.privacy')}</p>
            {ask.error && (
              <p role="alert" className="text-sm text-red-600 dark:text-red-400">
                {errorMessage(ask.error)}
              </p>
            )}
          </form>
        ) : (
          <p className="rounded-lg bg-ink-50 px-3 py-2 text-sm text-ink-600 dark:bg-ink-800/60 dark:text-ink-300">
            {t('ask.noModel')}
          </p>
        )}
      </Card>

      <Card
        header={
          <button
            type="button"
            className="inline-flex items-center gap-1.5 text-sm font-semibold"
            aria-expanded={builderOpen || !s.llm_available}
            onClick={() => setBuilderOpen((o) => !o)}
            disabled={!s.llm_available}
          >
            <ChevronRight
              className={`h-4 w-4 transition-transform ${builderOpen || !s.llm_available ? 'rotate-90' : ''}`}
              aria-hidden
            />
            <Wrench className="h-4 w-4 text-ink-500" aria-hidden />
            {t('ask.builder.title')}
          </button>
        }
      >
        {(builderOpen || !s.llm_available) && (
          <QueryBuilder
            schema={s}
            state={builder}
            onChange={setBuilder}
            busy={busy}
            error={run.error}
            onRun={(plan) => run.mutate(plan)}
          />
        )}
        {!builderOpen && s.llm_available && <p className="hint">{t('ask.builder.hint')}</p>}
      </Card>

      {turns.error && (
        <p role="alert" className="text-sm text-red-600 dark:text-red-400">
          {errorMessage(turns.error)}
        </p>
      )}
      {list.length === 0 && !turns.isPending && (
        <p className="px-1 text-sm text-ink-500 dark:text-ink-400">{t('ask.empty')}</p>
      )}
      {wsId && list.length > 0 ? (
        <div className="flex justify-end">
          <AskDataScienceButton
            wsId={wsId}
            context={{
              kind: 'question',
              name: list[list.length - 1]?.question ?? undefined,
              extra: { text: list[list.length - 1]?.question ?? '', data_source_id: dataSourceId },
            }}
            defaultQuestion={list[list.length - 1]?.question ?? undefined}
          />
        </div>
      ) : null}
      <ol className="space-y-4" aria-label={t('ask.historyAria')}>
        {list.map((turn) => (
          <li key={turn.id}>
            <TurnCard
              turn={turn}
              onRemove={() => remove.mutate(turn.id)}
              onEdit={(state) => {
                setBuilder(state);
                setBuilderOpen(true);
              }}
            />
          </li>
        ))}
      </ol>
      <div ref={endRef} />

      <ConfirmDialog
        open={confirmClear}
        title={t('ask.clearTitle')}
        body={t('ask.clearBody')}
        confirmLabel={t('ask.clear')}
        pending={clear.isPending}
        error={clear.error ? errorMessage(clear.error) : undefined}
        onConfirm={() => clear.mutate()}
        onClose={() => setConfirmClear(false)}
      />
    </div>
  );
}

// ───────────────────────────────────────────────────────── builder

interface QueryBuilderProps {
  schema: AskSchema;
  state: BuilderState;
  onChange: (s: BuilderState) => void;
  busy: boolean;
  error: unknown;
  onRun: (plan: unknown) => void;
}

function QueryBuilder({ schema, state, onChange, busy, error, onRun }: QueryBuilderProps) {
  const { t } = useTranslation('data');
  const tx = t as unknown as Translate;
  const cols = schema.columns;
  const byName = useMemo(() => new Map(cols.map((c) => [c.name, c])), [cols]);
  const numeric = cols.filter((c) => c.kind === 'numeric');
  const set = (patch: Partial<BuilderState>) => onChange({ ...state, ...patch });
  const plan = builderToPlan(state, cols);
  const needsColumn = state.fn !== 'count';
  const measureCols: AskColumn[] =
    state.fn === 'sum' || state.fn === 'mean' || state.fn === 'median'
      ? numeric
      : state.fn === 'min' || state.fn === 'max'
        ? cols.filter((c) => c.kind === 'numeric' || c.kind === 'datetime')
        : cols;
  const byCol = byName.get(state.by);

  const fnOptions = schema.functions.map((f) => ({ value: f, label: tx(`ask.builder.fn.${f}`) }));
  const colOption = (c: AskColumn) => ({ value: c.name, label: c.name });

  const setFilter = (i: number, patch: Partial<BuilderFilter>) =>
    set({ filters: state.filters.map((f, j) => (j === i ? { ...f, ...patch } : f)) });

  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <HelpLabel htmlFor="ask-fn" help="data.askCalculate">
            {t('ask.builder.calculate')}
          </HelpLabel>
          <Select
            id="ask-fn"
            value={state.fn}
            options={fnOptions}
            onChange={(v) => set({ fn: v as AskFn, measure: '' })}
          />
        </div>
        {needsColumn && (
          <div>
            <HelpLabel htmlFor="ask-measure" help="data.askMeasure">
              {t('ask.builder.ofColumn')}
            </HelpLabel>
            <Select
              id="ask-measure"
              value={state.measure}
              options={[{ value: '', label: t('ask.builder.choose') }, ...measureCols.map(colOption)]}
              onChange={(v) => set({ measure: v })}
            />
          </div>
        )}
        <div>
          <div className="flex items-center gap-1">
            <label className="field !mb-0" htmlFor="ask-by">
              {t('ask.builder.by')}
            </label>
            <HelpTip id="data.askBuilder" />
          </div>
          <div className="mb-1.5" />
          <Select
            id="ask-by"
            value={state.by}
            options={[{ value: '', label: t('ask.builder.noGroup') }, ...cols.map(colOption)]}
            onChange={(v) => set({ by: v, byHow: '' })}
          />
        </div>
        {byCol && (byCol.kind === 'datetime' || byCol.kind === 'numeric') && (
          <div>
            <HelpLabel htmlFor="ask-how" help="data.askGroupHow">
              {t('ask.builder.how')}
            </HelpLabel>
            <Select
              id="ask-how"
              value={state.byHow}
              options={[
                { value: '', label: t('ask.builder.asIs') },
                ...(byCol.kind === 'datetime'
                  ? schema.date_parts.map((p) => ({ value: p, label: tx(`ask.part.${p}`) }))
                  : BINS.map((b) => ({ value: b, label: t('ask.builder.bins', { count: Number(b.slice(5)) }) }))),
              ]}
              onChange={(v) => set({ byHow: v })}
            />
          </div>
        )}
      </div>

      <fieldset className="space-y-2">
        <legend className="field">
          <WithHelp id="data.askFilters">{t('ask.builder.filters')}</WithHelp>
        </legend>
        {state.filters.map((f, i) => {
          const col = byName.get(f.column);
          const kind = f.part ? 'numeric' : (col?.kind ?? 'categorical');
          const ops = schema.operators[kind] ?? [];
          return (
            <div key={i} className="flex flex-wrap items-center gap-2" data-testid="ask-filter">
              <Select
                aria-label={t('ask.builder.filterColumn')}
                className="min-w-[8rem] flex-1"
                value={f.column}
                options={cols.map(colOption)}
                onChange={(v) => {
                  const c = byName.get(v);
                  setFilter(i, { column: v, part: '', op: defaultOp(c?.kind), value: '' });
                }}
              />
              {col?.kind === 'datetime' && (
                <Select
                  aria-label={t('ask.builder.how')}
                  className="min-w-[6rem]"
                  value={f.part}
                  options={[
                    { value: '', label: t('ask.builder.asIs') },
                    ...schema.date_parts.map((p) => ({ value: p, label: tx(`ask.part.${p}`) })),
                  ]}
                  onChange={(v) =>
                    setFilter(i, { part: v as BuilderFilter['part'], op: v ? 'eq' : 'gte', value: '' })
                  }
                />
              )}
              <Select
                aria-label={t('ask.builder.filterOp')}
                className="min-w-[7rem]"
                value={f.op}
                options={ops.map((o) => ({ value: o, label: tx(`ask.op.${o}`) }))}
                onChange={(v) => setFilter(i, { op: v })}
              />
              {opNeedsValue(f.op) &&
                (col?.kind === 'boolean' ? (
                  <Select
                    aria-label={t('ask.builder.filterValue')}
                    className="min-w-[6rem]"
                    value={f.value}
                    options={[
                      { value: '', label: t('ask.builder.choose') },
                      { value: 'true', label: t('ask.builder.yes') },
                      { value: 'false', label: t('ask.builder.no') },
                    ]}
                    onChange={(v) => setFilter(i, { value: v })}
                  />
                ) : (
                  <input
                    className="input !w-auto min-w-[8rem] flex-1"
                    aria-label={t('ask.builder.filterValue')}
                    type={col?.kind === 'datetime' && !f.part ? 'date' : 'text'}
                    inputMode={col?.kind === 'numeric' || f.part ? 'decimal' : undefined}
                    list={col?.samples?.length ? `ask-samples-${i}` : undefined}
                    placeholder={f.op === 'in' || f.op === 'not_in' || f.op === 'between' ? t('ask.builder.commaHint') : ''}
                    value={f.value}
                    onChange={(e) => setFilter(i, { value: e.target.value })}
                  />
                ))}
              {col?.samples?.length ? (
                <datalist id={`ask-samples-${i}`}>
                  {col.samples.map((v) => (
                    <option key={v} value={v} />
                  ))}
                </datalist>
              ) : null}
              <button
                type="button"
                className="btn-ghost !px-2 !py-1 text-xs"
                onClick={() => set({ filters: state.filters.filter((_, j) => j !== i) })}
              >
                {t('ask.builder.removeFilter')}
              </button>
            </div>
          );
        })}
        {state.filters.length < MAX_BUILDER_FILTERS && cols.length > 0 && (
          <button
            type="button"
            className="btn-secondary !py-1 text-xs"
            onClick={() => set({ filters: [...state.filters, emptyFilter(cols)] })}
          >
            {t('ask.builder.addFilter')}
          </button>
        )}
      </fieldset>

      <div className="grid gap-3 sm:grid-cols-3">
        <div>
          <HelpLabel htmlFor="ask-order" help="data.askOrder">
            {t('ask.builder.order')}
          </HelpLabel>
          <Select
            id="ask-order"
            value={state.order}
            options={[
              { value: 'desc', label: t('ask.builder.highFirst') },
              { value: 'asc', label: t('ask.builder.lowFirst') },
              { value: 'none', label: t('ask.builder.natural') },
            ]}
            onChange={(v) => set({ order: v as BuilderState['order'] })}
          />
        </div>
        <div>
          <HelpLabel htmlFor="ask-limit" help="data.askLimit">
            {t('ask.builder.limit')}
          </HelpLabel>
          <Select
            id="ask-limit"
            value={String(state.limit)}
            options={[5, 10, 20, 50, 100].map((n) => ({ value: String(n), label: String(n) }))}
            onChange={(v) => set({ limit: Number(v) })}
          />
        </div>
        <div>
          <HelpLabel htmlFor="ask-chart" help="data.askChart">
            {t('ask.builder.chart')}
          </HelpLabel>
          <Select
            id="ask-chart"
            value={state.chart}
            options={[
              { value: '', label: t('ask.builder.noChart') },
              ...schema.chart_types.map((c) => ({ value: c, label: tx(`ask.chartType.${c}`) })),
            ]}
            onChange={(v) => set({ chart: v as '' | AskChartType })}
          />
        </div>
      </div>

      {error ? (
        <p role="alert" className="text-sm text-red-600 dark:text-red-400">
          {errorMessage(error)}
        </p>
      ) : null}
      <button
        type="button"
        className="btn-primary"
        disabled={busy || !plan || !builderUsable(state)}
        onClick={() => plan && onRun(plan)}
      >
        {busy ? t('ask.builder.running') : t('ask.builder.run')}
      </button>
    </div>
  );
}

// ───────────────────────────────────────────────────────── one answer

function cell(v: string | number | boolean | null): string {
  if (v === null || v === undefined) return '';
  if (typeof v === 'number') return Number.isInteger(v) ? formatInteger(v) : formatNumber(v, { maximumFractionDigits: 4 });
  return String(v);
}

/** Which agreed definition an answer used, or a plain warning that it was computed ad hoc. */
function MetricNote({ info }: { info: AskMetricInfo }) {
  const { t } = useTranslation('data');
  return (
    <div className="space-y-1" data-testid="metric-note">
      {info.used.map((m) => (
        <p key={m.slug} className="flex flex-wrap items-center gap-1 text-xs text-ink-700 dark:text-ink-200">
          <BookOpen className="h-3.5 w-3.5 text-emerald-600" aria-hidden />
          <span data-i18n-ignore>
            {m.approved_by
              ? t('ask.metric.using', { name: m.name, version: m.version, by: m.approved_by })
              : t('ask.metric.usingNoApprover', { name: m.name, version: m.version })}
          </span>
          <HelpTip id="data.metricDefinition" />
        </p>
      ))}
      {info.adhoc && (
        <p className="flex items-start gap-1 text-xs text-amber-800 dark:text-amber-300" role="note">
          <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
          <span>{info.reason === 'matched_not_used' ? t('ask.metric.adhocMissed') : t('ask.metric.adhoc')}</span>
        </p>
      )}
    </div>
  );
}

function TurnCard({
  turn,
  onRemove,
  onEdit,
}: {
  turn: AskTurn;
  onRemove: () => void;
  onEdit: (s: BuilderState) => void;
}) {
  const { t } = useTranslation('data');
  const tx = t as unknown as Translate;
  const result = turn.result;
  const editable = planToBuilder(turn.plan);
  const steps = turn.plan ? planSteps(turn.plan, tx) : [];
  return (
    <article className="space-y-3 rounded-xl border border-[#ececef] bg-white p-3.5 dark:border-ink-800 dark:bg-ink-900">
      <header className="flex items-start gap-2">
        <h3 className="min-w-0 flex-1 break-words text-sm font-semibold text-ink-900 dark:text-ink-50">
          {/* the user's own words */}
          {turn.question ? <span data-i18n-ignore>{turn.question}</span> : t('ask.builtQuery')}
        </h3>
        <button
          type="button"
          className="btn-ghost !px-2 !py-1"
          aria-label={t('ask.removeTurn')}
          onClick={onRemove}
        >
          <Trash2 className="h-3.5 w-3.5" aria-hidden />
        </button>
      </header>

      {turn.error_code === 'ask_unanswerable' && (
        <p className="text-sm text-ink-700 dark:text-ink-200">
          {t('ask.unanswerable')} {turn.summary ? <span data-i18n-ignore>{turn.summary}</span> : null}
        </p>
      )}
      {turn.summary && !turn.error_code && (
        <p className="text-sm text-ink-800 dark:text-ink-100" data-i18n-ignore>
          {turn.summary}
        </p>
      )}

      {turn.metric_info && <MetricNote info={turn.metric_info} />}

      {result && (
        <>
          {result.rows.length === 0 ? (
            <p className="text-sm text-ink-500">{t('ask.noRows')}</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-xs text-ink-500 dark:text-ink-400">
                    {result.columns.map((c) => (
                      <th key={c} className="px-2 py-1 font-medium" data-i18n-ignore>
                        {c}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {result.rows.slice(0, TABLE_ROWS).map((r, i) => (
                    <tr key={i} className="border-t border-[#f1f1f3] dark:border-ink-800">
                      {r.map((v, j) => (
                        <td key={j} className="px-2 py-1 tabular-nums text-ink-700 dark:text-ink-200" data-i18n-ignore>
                          {cell(v)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="hint">
            {result.rows.length > TABLE_ROWS
              ? t('ask.showing', { shown: TABLE_ROWS, total: result.rows.length })
              : t('ask.rowsCount', { count: result.rows.length })}
            {' · '}
            {t('ask.matched', { matched: formatInteger(result.matched_rows), total: formatInteger(result.input_rows) })}
            {result.correlation !== null &&
              ` · ${t('ask.correlation', { value: formatNumber(result.correlation, { maximumFractionDigits: 2 }) })}`}
          </p>
          {turn.figure && (
            <PlotlyFigure
              figure={turn.figure}
              height={300}
              showDataTable={false}
              ariaLabel={t('ask.chartAria')}
            />
          )}
        </>
      )}

      {turn.plan && (
        <details className="group text-sm">
          <summary className="cursor-pointer select-none text-xs font-medium text-ink-600 dark:text-ink-300">
            {t('ask.how')}
          </summary>
          <ol className="mt-2 list-decimal space-y-0.5 pl-5 text-ink-700 dark:text-ink-200">
            {steps.map((s, i) => (
              <li key={i} data-i18n-ignore>
                {s}
              </li>
            ))}
          </ol>
          <pre
            className="mt-2 max-h-48 overflow-auto rounded-lg bg-ink-50 p-2 font-mono text-xs text-ink-700 dark:bg-ink-800/60 dark:text-ink-200"
            data-i18n-ignore
          >
            {JSON.stringify(turn.plan, null, 2)}
          </pre>
          <p className="hint mt-1">
            {turn.source === 'llm' && turn.model ? t('ask.byModel', { model: turn.model }) : t('ask.byYou')}
          </p>
          {editable && (
            <button type="button" className="btn-secondary mt-2 !py-1 text-xs" onClick={() => onEdit(editable)}>
              {t('ask.edit')}
            </button>
          )}
        </details>
      )}
    </article>
  );
}
