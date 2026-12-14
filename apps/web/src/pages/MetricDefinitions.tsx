/**
 * Settings > Metric definitions: the agreed way to compute "net sales", "orders",
 * "average order value". Writers draft and edit; only workspace owners and admins
 * approve. Ask your data and Why it changed read the approved version only.
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useEffect, useMemo, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { BadgeCheck, History, Pencil, Plus, Ruler, Trash2 } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { askDataApi, dataSourcesApi } from '@/api/endpoints';
import { metricsApi } from '@/api/metrics';
import type {
  MetricAggregation,
  MetricDefinition,
  MetricFilter,
  MetricSpec,
  MetricSpecInput,
  MetricUnit,
} from '@/api/metrics';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { formatDateTime } from '@/i18n/format';

/** Translator for keys built at run time (the catalogue test checks them). */
type Translate = (key: string, options?: Record<string, unknown>) => string;

const AGGREGATIONS: MetricAggregation[] = ['sum', 'count', 'count_distinct', 'avg', 'ratio'];
const UNITS: MetricUnit[] = ['money', 'count', 'percent', 'other'];
const FILTER_OPS = ['eq', 'ne', 'gt', 'gte', 'lt', 'lte', 'in', 'not_in', 'is_null', 'not_null'];

export interface FormState {
  name: string;
  synonymsEn: string;
  synonymsEs: string;
  description: string;
  aggregation: MetricAggregation;
  expression: string;
  column: string;
  numerator: string;
  denominator: string;
  filters: Array<{ column: string; op: string; value: string }>;
  timeColumn: string;
  unit: MetricUnit;
  currency: string;
}

// eslint-disable-next-line react-refresh/only-export-components
export const EMPTY_FORM: FormState = {
  name: '',
  synonymsEn: '',
  synonymsEs: '',
  description: '',
  aggregation: 'sum',
  expression: '',
  column: '',
  numerator: '',
  denominator: '',
  filters: [],
  timeColumn: '',
  unit: 'money',
  currency: '',
};

const words = (s: string): string[] =>
  s
    .split(',')
    .map((w) => w.trim())
    .filter(Boolean);

/** "12", "true", "a, b" -> the typed value the server expects (kind is checked there). */
// eslint-disable-next-line react-refresh/only-export-components
export function parseFilterValue(op: string, raw: string): unknown {
  if (op === 'is_null' || op === 'not_null') return undefined;
  const one = (v: string): unknown => {
    const s = v.trim();
    if (s === 'true') return true;
    if (s === 'false') return false;
    return s !== '' && Number.isFinite(Number(s)) ? Number(s) : s;
  };
  if (op === 'in' || op === 'not_in') return raw.split(',').map(one);
  return one(raw);
}

function valueText(v: unknown): string {
  if (v === undefined || v === null) return '';
  return Array.isArray(v) ? v.join(', ') : String(v);
}

// eslint-disable-next-line react-refresh/only-export-components
export function specToForm(s: MetricSpec | null | undefined): FormState {
  if (!s) return EMPTY_FORM;
  return {
    name: s.name,
    synonymsEn: s.synonyms.en.join(', '),
    synonymsEs: s.synonyms.es.join(', '),
    description: s.description ?? '',
    aggregation: s.aggregation,
    expression: s.expression ?? '',
    column: s.column ?? '',
    numerator: s.numerator ?? '',
    denominator: s.denominator ?? '',
    filters: s.filters.map((f) => ({ column: f.column, op: f.op, value: valueText(f.value) })),
    timeColumn: s.time_column ?? '',
    unit: s.unit,
    currency: s.currency ?? '',
  };
}

// eslint-disable-next-line react-refresh/only-export-components
export function formToSpec(f: FormState): MetricSpecInput {
  const filters: MetricFilter[] = f.filters
    .filter((x) => x.column)
    .map((x) => {
      const value = parseFilterValue(x.op, x.value);
      return value === undefined ? { column: x.column, op: x.op } : { column: x.column, op: x.op, value };
    });
  const agg = f.aggregation;
  return {
    name: f.name.trim(),
    synonyms: { en: words(f.synonymsEn), es: words(f.synonymsEs) },
    description: f.description.trim() || null,
    aggregation: agg,
    expression: agg === 'sum' || agg === 'avg' ? f.expression.trim() : null,
    column: agg === 'count_distinct' ? f.column : null,
    numerator: agg === 'ratio' ? f.numerator : null,
    denominator: agg === 'ratio' ? f.denominator : null,
    filters: agg === 'ratio' ? [] : filters,
    time_column: f.timeColumn || null,
    unit: f.unit,
    currency: f.unit === 'money' && f.currency.trim() ? f.currency.trim() : null,
  };
}

function StatusBadge({ m }: { m: MetricDefinition }) {
  const { t } = useTranslation('settings');
  if (m.status === 'approved') {
    return (
      <span className="pill-success">
        {t('metrics.approvedV', { version: m.approved_version })}
      </span>
    );
  }
  return <span className="pill-neutral">{t('metrics.draft')}</span>;
}

interface EditorProps {
  open: boolean;
  onClose: () => void;
  initial: FormState;
  editing: MetricDefinition | null;
  columns: Array<{ name: string; kind: string }>;
  siblings: MetricDefinition[];
  pending: boolean;
  error: string | null;
  onSubmit: (state: FormState) => void;
}

export function MetricEditor({ open, onClose, initial, editing, columns, siblings, pending, error, onSubmit }: EditorProps) {
  const { t } = useTranslation('settings');
  const tx = t as unknown as Translate;
  const [f, setF] = useState<FormState>(initial);
  useEffect(() => {
    if (open) setF(initial);
  }, [open, initial]);
  const set = (patch: Partial<FormState>) => setF((s) => ({ ...s, ...patch }));
  const colOptions = [{ value: '', label: t('metrics.choose') }, ...columns.map((c) => ({ value: c.name, label: c.name }))];
  const dateOptions = [
    { value: '', label: t('metrics.none') },
    ...columns.filter((c) => c.kind === 'datetime').map((c) => ({ value: c.name, label: c.name })),
  ];
  const others = siblings.filter((s) => s.id !== editing?.id && s.spec && s.spec.aggregation !== 'ratio');
  const metricOptions = [{ value: '', label: t('metrics.choose') }, ...others.map((s) => ({ value: s.slug, label: s.name }))];
  const submit = (e: FormEvent) => {
    e.preventDefault();
    onSubmit(f);
  };
  const needsFormula = f.aggregation === 'sum' || f.aggregation === 'avg';
  const ready =
    f.name.trim() !== '' &&
    (!needsFormula || f.expression.trim() !== '') &&
    (f.aggregation !== 'count_distinct' || f.column !== '') &&
    (f.aggregation !== 'ratio' || (f.numerator !== '' && f.denominator !== ''));
  const approvedEdit = editing?.status === 'approved' && !editing.has_pending_draft;
  return (
    <Dialog
      open={open}
      onClose={onClose}
      size="lg"
      title={editing ? t('metrics.editTitle', { name: editing.name }) : t('metrics.newTitle')}
      description={approvedEdit ? t('metrics.newVersionNote') : undefined}
    >
      <form onSubmit={submit} className="space-y-4" aria-label={t('metrics.formAria')}>
        <HelpLabel help="data.mdName" label={<span className="field">{t('metrics.name')}</span>} className="block space-y-1">
          
          <input
            value={f.name}
            onChange={(e) => set({ name: e.target.value })}
            maxLength={80}
            className="w-full rounded-md border border-ink-300 bg-white px-3 py-1.5 text-[13.5px] dark:border-ink-600 dark:bg-ink-900"
          />
        </HelpLabel>
        <div className="grid gap-3 sm:grid-cols-2">
          <HelpLabel help="data.metricSynonyms" label={<span className="field inline-flex items-center gap-1">{t('metrics.synonymsEn')}</span>} className="block space-y-1">
            <input
              value={f.synonymsEn}
              onChange={(e) => set({ synonymsEn: e.target.value })}
              placeholder={t('metrics.synonymsPlaceholderEn')}
              className="w-full rounded-md border border-ink-300 bg-white px-3 py-1.5 text-[13.5px] dark:border-ink-600 dark:bg-ink-900"
            />
          </HelpLabel>
          <HelpLabel help="data.metricSynonyms" label={<span className="field">{t('metrics.synonymsEs')}</span>} className="block space-y-1">
            
            <input
              value={f.synonymsEs}
              onChange={(e) => set({ synonymsEs: e.target.value })}
              placeholder={t('metrics.synonymsPlaceholderEs')}
              className="w-full rounded-md border border-ink-300 bg-white px-3 py-1.5 text-[13.5px] dark:border-ink-600 dark:bg-ink-900"
            />
          </HelpLabel>
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1">
            <HelpLabel htmlFor="metric-agg" help="data.mdAggregation">
              {t('metrics.aggregation')}
            </HelpLabel>
            <Select
              id="metric-agg"
              value={f.aggregation}
              onChange={(v) => set({ aggregation: v as MetricAggregation })}
              options={AGGREGATIONS.map((a) => ({ value: a, label: tx(`metrics.agg.${a}`) }))}
            />
          </div>
          {needsFormula && (
            <HelpLabel help="data.metricFormula" label={<span className="field inline-flex items-center gap-1">{t('metrics.formula')}</span>} className="block space-y-1">
              <input
                value={f.expression}
                onChange={(e) => set({ expression: e.target.value })}
                placeholder={t('metrics.formulaPlaceholder')}
                spellCheck={false}
                maxLength={300}
                className="w-full rounded-md border border-ink-300 bg-white px-3 py-1.5 font-mono text-[13px] dark:border-ink-600 dark:bg-ink-900"
              />
            </HelpLabel>
          )}
          {f.aggregation === 'count_distinct' && (
            <div className="space-y-1">
              <HelpLabel htmlFor="metric-col" help="data.mdCountColumn">
                {t('metrics.countColumn')}
              </HelpLabel>
              <Select id="metric-col" value={f.column} onChange={(v) => set({ column: v })} options={colOptions} />
            </div>
          )}
        </div>
        {f.aggregation === 'ratio' && (
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1">
              <HelpLabel htmlFor="metric-num" help="data.mdNumerator">
                {t('metrics.numerator')}
              </HelpLabel>
              <Select id="metric-num" value={f.numerator} onChange={(v) => set({ numerator: v })} options={metricOptions} />
            </div>
            <div className="space-y-1">
              <HelpLabel htmlFor="metric-den" help="data.mdDenominator">
                {t('metrics.denominator')}
              </HelpLabel>
              <Select id="metric-den" value={f.denominator} onChange={(v) => set({ denominator: v })} options={metricOptions} />
            </div>
          </div>
        )}
        {f.aggregation !== 'ratio' && (
          <fieldset className="space-y-2">
            <legend className="field inline-flex items-center gap-1">
              {t('metrics.filters')} <HelpTip id="data.metricFilters" />
            </legend>
            {f.filters.map((flt, i) => (
              <div key={i} className="flex flex-wrap items-center gap-2">
                <Select
                  aria-label={t('metrics.filterColumn')}
                  value={flt.column}
                  onChange={(v) => set({ filters: f.filters.map((x, j) => (j === i ? { ...x, column: v } : x)) })}
                  options={colOptions}
                  className="min-w-[8rem] flex-1"
                />
                <Select
                  aria-label={t('metrics.filterOp')}
                  value={flt.op}
                  onChange={(v) => set({ filters: f.filters.map((x, j) => (j === i ? { ...x, op: v } : x)) })}
                  options={FILTER_OPS.map((o) => ({ value: o, label: tx(`metrics.op.${o}`) }))}
                  className="min-w-[8rem]"
                />
                {flt.op !== 'is_null' && flt.op !== 'not_null' && (
                  <input
                    aria-label={t('metrics.filterValue')}
                    value={flt.value}
                    onChange={(e) =>
                      set({ filters: f.filters.map((x, j) => (j === i ? { ...x, value: e.target.value } : x)) })
                    }
                    placeholder={flt.op === 'in' || flt.op === 'not_in' ? t('metrics.commaHint') : ''}
                    className="min-w-[8rem] flex-1 rounded-md border border-ink-300 bg-white px-3 py-1.5 text-[13px] dark:border-ink-600 dark:bg-ink-900"
                  />
                )}
                <Button
                  variant="ghost"
                  icon={Trash2}
                  aria-label={t('metrics.removeFilter')}
                  onClick={() => set({ filters: f.filters.filter((_, j) => j !== i) })}
                />
              </div>
            ))}
            {f.filters.length < 8 && (
              <Button icon={Plus} onClick={() => set({ filters: [...f.filters, { column: '', op: 'eq', value: '' }] })}>
                {t('metrics.addFilter')}
              </Button>
            )}
          </fieldset>
        )}
        <div className="grid gap-3 sm:grid-cols-3">
          <div className="space-y-1">
            <HelpLabel htmlFor="metric-time" help="data.mdTimeColumn">
              {t('metrics.timeColumn')}
            </HelpLabel>
            <Select id="metric-time" value={f.timeColumn} onChange={(v) => set({ timeColumn: v })} options={dateOptions} />
          </div>
          <div className="space-y-1">
            <HelpLabel htmlFor="metric-unit" help="data.mdUnit">
              {t('metrics.unit')}
            </HelpLabel>
            <Select
              id="metric-unit"
              value={f.unit}
              onChange={(v) => set({ unit: v as MetricUnit })}
              options={UNITS.map((u) => ({ value: u, label: tx(`metrics.unitName.${u}`) }))}
            />
          </div>
          {f.unit === 'money' && (
            <HelpLabel help="data.mdCurrency" label={<span className="field">{t('metrics.currency')}</span>} className="block space-y-1">
              
              <input
                value={f.currency}
                onChange={(e) => set({ currency: e.target.value })}
                maxLength={3}
                placeholder="EUR"
                className="w-full rounded-md border border-ink-300 bg-white px-3 py-1.5 text-[13.5px] uppercase dark:border-ink-600 dark:bg-ink-900"
              />
            </HelpLabel>
          )}
        </div>
        <HelpLabel help="data.mdDescription" label={<span className="field">{t('metrics.description')}</span>} className="block space-y-1">
          
          <textarea
            value={f.description}
            onChange={(e) => set({ description: e.target.value })}
            rows={2}
            maxLength={400}
            className="w-full rounded-md border border-ink-300 bg-white px-3 py-1.5 text-[13.5px] dark:border-ink-600 dark:bg-ink-900"
          />
        </HelpLabel>
        {error ? (
          <p role="alert" className="text-[13px] text-red-600 dark:text-red-400">
            {error}
          </p>
        ) : null}
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>{t('metrics.cancel')}</Button>
          <Button type="submit" variant="primary" disabled={!ready || pending}>
            {pending ? t('metrics.saving') : t('metrics.save')}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Versions({ id }: { id: string }) {
  const { t } = useTranslation('settings');
  const tx = t as unknown as Translate;
  const q = useQuery({ queryKey: ['metric', id], queryFn: () => metricsApi.get(id) });
  if (!q.data) return <p className="text-[12px] text-ink-500">{t('metrics.loading')}</p>;
  return (
    <ol className="space-y-1 border-t border-ink-200 pt-2 text-[12.5px] dark:border-ink-700" aria-label={t('metrics.historyAria')}>
      {[...(q.data.versions ?? [])].reverse().map((v) => (
        <li key={v.version} className="flex flex-wrap gap-x-2 text-ink-700 dark:text-ink-200">
          <strong>v{v.version}</strong>
          <span>{tx(`metrics.versionStatus.${v.status}`)}</span>
          {v.approved_by ? (
            <span>
              {t('metrics.approvedByOn', { by: v.approved_by, date: v.approved_at ? formatDateTime(v.approved_at) : '' })}
            </span>
          ) : (
            <span>{t('metrics.createdBy', { by: v.created_by ?? '-' })}</span>
          )}
          {v.note ? <span className="text-ink-500">· {v.note}</span> : null}
        </li>
      ))}
    </ol>
  );
}

export function MetricDefinitions() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const sources = useQuery({ queryKey: ['data-sources', wsId], queryFn: () => dataSourcesApi.list(wsId), enabled: !!wsId });
  const [sourceId, setSourceId] = useState('');
  const sourceList = useMemo(() => sources.data ?? [], [sources.data]);
  useEffect(() => {
    if (!sourceId && sourceList.length > 0) setSourceId(sourceList[0].id);
  }, [sourceId, sourceList]);

  const list = useQuery({
    queryKey: ['metrics', wsId, sourceId],
    queryFn: () => metricsApi.list(wsId, sourceId),
    enabled: !!wsId && !!sourceId,
  });
  const schema = useQuery({
    queryKey: ['ask-schema', sourceId],
    queryFn: () => askDataApi.schema(sourceId),
    enabled: !!sourceId,
    retry: false,
  });
  const refresh = () => qc.invalidateQueries({ queryKey: ['metrics', wsId] });
  const items = list.data?.items ?? [];
  const canWrite = list.data?.can_write === true;
  const canApprove = list.data?.can_approve === true;

  const [editor, setEditor] = useState<{ open: boolean; editing: MetricDefinition | null }>({ open: false, editing: null });
  const [toRemove, setToRemove] = useState<MetricDefinition | null>(null);
  const [history, setHistory] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // First visit of a data source without definitions: draft the usual ones from its columns.
  const tried = useRef(new Set<string>());
  const suggest = useMutation({
    mutationFn: (id: string) => metricsApi.suggest(id),
    onSuccess: (r) => {
      if (r.created.length > 0) setNotice(t('metrics.suggested', { count: r.created.length }));
      void refresh();
    },
  });
  useEffect(() => {
    if (list.isSuccess && canWrite && items.length === 0 && sourceId && !tried.current.has(sourceId)) {
      tried.current.add(sourceId);
      suggest.mutate(sourceId);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [list.isSuccess, canWrite, items.length, sourceId]);

  const save = useMutation({
    mutationFn: (f: FormState) =>
      editor.editing
        ? metricsApi.update(editor.editing.id, formToSpec(f))
        : metricsApi.create(wsId, sourceId, formToSpec(f)),
    onSuccess: () => {
      setEditor({ open: false, editing: null });
      void refresh();
    },
  });
  const approve = useMutation({
    mutationFn: (id: string) => metricsApi.approve(id),
    onSuccess: () => void refresh(),
  });
  const remove = useMutation({
    mutationFn: (id: string) => metricsApi.remove(id),
    onSuccess: () => {
      setToRemove(null);
      void refresh();
    },
  });

  const initial = useMemo(
    () => specToForm(editor.editing ? (editor.editing.draft_spec ?? editor.editing.spec) : null),
    [editor.editing],
  );

  return (
    <div className="space-y-5">
      <SectionHeader
        title={t('metrics.title')}
        description={t('metrics.subtitle')}
        help={<HelpTip id="data.metricDefinition" />}
      />
      <Card className="flex flex-wrap items-end gap-3 p-4">
        <div className="min-w-[14rem] flex-1 space-y-1">
          <HelpLabel htmlFor="metric-source" help="data.dataSource">
            {t('metrics.dataSource')}
          </HelpLabel>
          <Select
            id="metric-source"
            value={sourceId}
            onChange={setSourceId}
            options={sourceList.map((s) => ({ value: s.id, label: s.name }))}
          />
        </div>
        {canWrite && sourceId ? (
          <>
            <Button
              icon={Ruler}
              disabled={suggest.isPending}
              onClick={() => {
                setNotice(null);
                suggest.mutate(sourceId);
              }}
            >
              {t('metrics.suggest')}
            </Button>
            <Button variant="primary" icon={Plus} onClick={() => setEditor({ open: true, editing: null })}>
              {t('metrics.new')}
            </Button>
          </>
        ) : null}
      </Card>
      {notice ? (
        <p role="status" className="text-[13px] text-emerald-700 dark:text-emerald-400">
          {notice}
        </p>
      ) : null}
      {schema.isError ? <p className="text-[13px] text-ink-600 dark:text-ink-300">{t('metrics.sourceUnsupported')}</p> : null}
      {approve.isError ? (
        <p role="alert" className="text-[13px] text-red-600 dark:text-red-400">
          {errorMessage(approve.error)}
        </p>
      ) : null}

      {sourceList.length === 0 && sources.isSuccess ? (
        <EmptyState icon={Ruler} title={t('metrics.noSourcesTitle')} description={t('metrics.noSourcesBody')} />
      ) : list.isSuccess && items.length === 0 && !suggest.isPending ? (
        <EmptyState icon={Ruler} title={t('metrics.emptyTitle')} description={t('metrics.emptyBody')} />
      ) : (
        <ul className="space-y-3" aria-label={t('metrics.listAria')}>
          {items.map((m) => (
            <li key={m.id}>
              <Card className="space-y-2 p-4">
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-[14px] font-semibold text-ink-900 dark:text-ink-50">{m.name}</h3>
                  <StatusBadge m={m} />
                  {m.has_pending_draft ? (
                    <span className="pill-accent">{t('metrics.pendingDraft', { version: m.draft_version })}</span>
                  ) : null}
                  {m.seeded ? <span className="pill-neutral">{t('metrics.suggestedBadge')}</span> : null}
                </div>
                <p className="text-[13px] text-ink-700 dark:text-ink-200">{m.formula_text}</p>
                {m.spec?.description ? (
                  <p className="text-[12.5px] text-ink-500 dark:text-ink-400">{m.spec.description}</p>
                ) : null}
                <p className="text-[12px] text-ink-500 dark:text-ink-400">
                  {[...(m.spec?.synonyms.en ?? []), ...(m.spec?.synonyms.es ?? [])].join(' · ')}
                  {m.owner?.name ? ` — ${t('metrics.owner', { name: m.owner.name })}` : ''}
                  {m.status === 'approved' && m.approved_by
                    ? ` — ${t('metrics.approvedByOn', { by: m.approved_by, date: m.approved_at ? formatDateTime(m.approved_at) : '' })}`
                    : ''}
                </p>
                <div className="flex flex-wrap gap-2">
                  {canApprove && (m.status === 'draft' || m.has_pending_draft) ? (
                    <Button
                      variant="primary"
                      icon={BadgeCheck}
                      disabled={approve.isPending}
                      onClick={() => approve.mutate(m.id)}
                    >
                      {t('metrics.approve')}
                    </Button>
                  ) : null}
                  {canWrite ? (
                    <Button icon={Pencil} onClick={() => setEditor({ open: true, editing: m })}>
                      {t('metrics.edit')}
                    </Button>
                  ) : null}
                  <Button icon={History} onClick={() => setHistory(history === m.id ? null : m.id)}>
                    {t('metrics.history')}
                  </Button>
                  {(canWrite && m.status === 'draft') || canApprove ? (
                    <Button variant="ghost" icon={Trash2} onClick={() => setToRemove(m)}>
                      {t('metrics.remove')}
                    </Button>
                  ) : null}
                </div>
                {!canApprove && m.status === 'draft' ? (
                  <p className="text-[12px] text-ink-500 dark:text-ink-400">{t('metrics.needsAdmin')}</p>
                ) : null}
                {history === m.id ? <Versions id={m.id} /> : null}
              </Card>
            </li>
          ))}
        </ul>
      )}

      <MetricEditor
        open={editor.open}
        onClose={() => {
          setEditor({ open: false, editing: null });
          save.reset();
        }}
        initial={initial}
        editing={editor.editing}
        columns={schema.data?.columns ?? []}
        siblings={items}
        pending={save.isPending}
        error={save.isError ? errorMessage(save.error) : null}
        onSubmit={(f) => save.mutate(f)}
      />
      <ConfirmDialog
        open={toRemove !== null}
        title={t('metrics.removeTitle')}
        body={t('metrics.removeBody', { name: toRemove?.name ?? '' })}
        confirmLabel={t('metrics.remove')}
        pending={remove.isPending}
        error={remove.isError ? errorMessage(remove.error) : undefined}
        onConfirm={() => toRemove && remove.mutate(toRemove.id)}
        onClose={() => setToRemove(null)}
      />
    </div>
  );
}
