/**
 * /workspaces/:wsId/projects/:projectId/tracking: the runs logged from code, as
 * a table driven by the server search (filter language, sort, paging). Columns
 * are chosen per experiment, runs can be grouped by a param or tag, nested runs
 * expand under their parent, and 2 to 20 runs can be compared.
 */
import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { keepPreviousData, useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { ArrowDown, ArrowUp, ChevronDown, ChevronRight, Columns3, GitCompare, RotateCcw, Trash2, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { trackingV2Api, type TrackingSearchRequest, type TrackingSearchRun } from '@/api/tracking';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import {
  ATTRIBUTE_COLUMNS,
  MAX_COMPARE,
  NAME_COLUMN,
  STATUS_CHIPS,
  buildFilter,
  cellValue,
  columnField,
  discoverKeys,
  groupRuns,
  loadColumns,
  nextSort,
  orderBy,
  saveColumns,
  splitColumn,
  type AttributeKey,
  type SortState,
} from '@/components/tracking/runsQuery';
import { Button } from '@/components/ui/Button';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { PageHeader } from '@/components/ui/PageHeader';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { RunStatusPill } from '@/components/ui/StatusPill';
import { useProjectAccess } from '@/hooks/useProjectAccess';
import { EMPTY_VALUE, formatDateTime, formatDecimal, formatDuration } from '@/i18n/format';

const PAGE_SIZE = 50;
const INCLUDE: TrackingSearchRequest['include'] = ['params', 'tags', 'metrics'];

function errorCode(e: unknown): string | undefined {
  return (e as { response?: { data?: { code?: string } } } | null)?.response?.data?.code;
}

export function TrackingRuns() {
  const { t } = useTranslation('tracking');
  const qc = useQueryClient();
  const { wsId = '', projectId = '' } = useParams<{ wsId: string; projectId: string }>();
  const [sp, setSp] = useSearchParams();
  const exp = sp.get('exp') ?? '';
  const view = sp.get('view') === 'deleted' ? 'deleted' : 'active';
  const parent = sp.get('parent') ?? '';
  const base = `/workspaces/${wsId}/projects/${projectId}`;
  const { canEdit } = useProjectAccess(projectId);
  const patch = (values: Record<string, string | null>) =>
    setSp(
      (prev) => {
        const next = new URLSearchParams(prev);
        for (const [k, v] of Object.entries(values)) {
          if (v) next.set(k, v);
          else next.delete(k);
        }
        return next;
      },
      { replace: true },
    );

  const [draft, setDraft] = useState('');
  const [text, setText] = useState('');
  const [statuses, setStatuses] = useState<string[]>([]);
  const [onlyParents, setOnlyParents] = useState(false);
  const [sort, setSort] = useState<SortState | null>(null);
  const [groupBy, setGroupBy] = useState('');
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [picked, setPicked] = useState<string[]>([]);
  const [confirm, setConfirm] = useState<'delete' | 'restore' | null>(null);

  const storeKey = `mymlflow.tracking.columns.${exp || `project:${projectId}`}`;
  const [columns, setColumnsState] = useState<string[]>(() => loadColumns(storeKey));
  useEffect(() => setColumnsState(loadColumns(storeKey)), [storeKey]);
  const setColumns = (c: string[]) => {
    setColumnsState(c);
    saveColumns(storeKey, c);
  };

  const exps = useQuery({
    queryKey: ['tracking-experiments', projectId],
    queryFn: () => trackingV2Api.experiments({ project_id: projectId, view: 'active' }),
    enabled: !!projectId,
  });

  const filter = buildFilter({ text, statuses, onlyParents, parentId: parent || undefined });
  const scope: Pick<TrackingSearchRequest, 'experiment_ids' | 'project_id'> = exp
    ? { experiment_ids: [exp] }
    : { project_id: projectId };
  const body: TrackingSearchRequest = {
    ...scope,
    ...(filter ? { filter } : {}),
    ...(sort ? { order_by: orderBy(sort) } : {}),
    max_results: PAGE_SIZE,
    view,
    include: INCLUDE,
  };
  const search = useInfiniteQuery({
    queryKey: ['tracking-search', body],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) => trackingV2Api.search(pageParam ? { ...body, page_token: pageParam } : body),
    getNextPageParam: (p) => p.next_page_token ?? undefined,
    enabled: !!projectId,
    retry: false,
    placeholderData: keepPreviousData,
  });
  const runs = useMemo(() => search.data?.pages.flatMap((p) => p.runs) ?? [], [search.data]);
  const total = search.data?.pages[search.data.pages.length - 1]?.total ?? null;
  const keys = useMemo(() => discoverKeys(runs), [runs]);

  const meanId = sort?.id.startsWith('metrics.') ? sort.id : (columns.find((c) => c.startsWith('metrics.')) ?? null);
  const groups = useMemo(() => (groupBy ? groupRuns(runs, groupBy, meanId) : null), [runs, groupBy, meanId]);

  const toggle = (id: string) => setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id]));
  const flip = (set: Set<string>, setter: (s: Set<string>) => void, k: string) => {
    const n = new Set(set);
    if (n.has(k)) n.delete(k);
    else n.add(k);
    setter(n);
  };

  const bulk = useMutation({
    mutationFn: (kind: 'delete' | 'restore') =>
      Promise.all(picked.map((id) => (kind === 'delete' ? trackingV2Api.deleteRun(id) : trackingV2Api.restoreRun(id)))),
    onSuccess: () => {
      setPicked([]);
      setConfirm(null);
      void qc.invalidateQueries({ queryKey: ['tracking-search'] });
      void qc.invalidateQueries({ queryKey: ['tracking-children'] });
      void qc.invalidateQueries({ queryKey: ['tracking-experiments'] });
    },
  });

  const invalid = search.isError && errorCode(search.error) === 'tracking_search_invalid';
  const canCompare = picked.length >= 2 && picked.length <= MAX_COMPARE;
  const colLabel = (id: string) => {
    const { group, key } = splitColumn(id);
    return group === 'attributes' ? t(`runs.attr.${key as AttributeKey}`) : key;
  };
  const rowProps = {
    columns,
    picked,
    onPick: toggle,
    expanded,
    onExpand: (id: string) => flip(expanded, setExpanded, id),
    scope: { ...scope, view } as Pick<TrackingSearchRequest, 'experiment_ids' | 'project_id' | 'view'>,
  };
  const colSpan = columns.length + 1;

  return (
    <div className="space-y-4">
      <PageHeader
        title={t('runs.title')}
        meta={
          <span className="inline-flex flex-wrap items-center gap-x-3 gap-y-1">
            <span>{t('runs.subtitle')}</span>
            <Link to={`${base}/runs`} className="text-accent-600 hover:underline dark:text-accent-400">
              {t('runs.allRuns')}
            </Link>
          </span>
        }
      />

      <div className="flex flex-wrap items-end gap-3">
        <label className="field">
          <span className="muted small">
            <WithHelp id="runs.trackingExperiment">{t('runs.experiment')}</WithHelp>
          </span>
          <select
            className="input"
            value={exp}
            onChange={(e) => {
              patch({ exp: e.target.value || null });
              setPicked([]);
              setSort(null);
            }}
          >
            <option value="">{t('runs.allExperiments')}</option>
            {(exps.data ?? []).map((x) => (
              <option key={x.id} value={x.id}>
                {x.name}
                {x.runs != null ? ` (${x.runs})` : ''}
              </option>
            ))}
          </select>
        </label>
        <div className="flex items-center gap-2">
          <span className="muted small">
            <WithHelp id="runs.trackingDeleted">{t('runs.view')}</WithHelp>
          </span>
          {(['active', 'deleted'] as const).map((v) => (
            <button
              key={v}
              type="button"
              aria-pressed={view === v}
              onClick={() => {
                patch({ view: v === 'deleted' ? 'deleted' : null });
                setPicked([]);
              }}
              className={`rounded-full border px-3 py-1 text-xs ${
                view === v
                  ? 'border-accent-600 bg-accent-50 text-accent-700 dark:bg-accent-500/10 dark:text-accent-300'
                  : 'border-ink-200 text-ink-600 dark:border-ink-700 dark:text-ink-300'
              }`}
            >
              {t(`runs.views.${v}`)}
            </button>
          ))}
        </div>
      </div>

      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          setText(draft);
        }}
      >
        <label className="field min-w-0 flex-1 basis-64">
          <span className="muted small">
            <WithHelp id="runs.trackingFilter">{t('runs.filter')}</WithHelp>
          </span>
          <input
            className="input font-mono"
            value={draft}
            spellCheck={false}
            placeholder={t('runs.filterPlaceholder')}
            onChange={(e) => setDraft(e.target.value)}
            aria-invalid={invalid || undefined}
          />
        </label>
        <Button type="submit" variant="primary">
          {t('runs.apply')}
        </Button>
        {(text || draft) && (
          <Button
            onClick={() => {
              setDraft('');
              setText('');
            }}
          >
            {t('runs.clear')}
          </Button>
        )}
      </form>
      {invalid && (
        <p role="alert" className="text-sm text-danger-600 dark:text-danger-400">
          {errorMessage(search.error)}
        </p>
      )}

      <div className="flex flex-wrap items-center gap-2" role="group" aria-label={t('runs.quickFilters')}>
        <span className="muted small">
          <WithHelp id="runs.trackingNested">{t('runs.quick')}</WithHelp>
        </span>
        {STATUS_CHIPS.map((s) => (
          <Chip
            key={s}
            on={statuses.includes(s)}
            onClick={() => setStatuses((cur) => (cur.includes(s) ? cur.filter((x) => x !== s) : [...cur, s]))}
          >
            {t(`runs.status.${s}`)}
          </Chip>
        ))}
        <Chip on={onlyParents} onClick={() => setOnlyParents((v) => !v)}>
          {t('runs.onlyParents')}
        </Chip>
        {parent && (
          <span className="inline-flex items-center gap-1 rounded-full bg-accent-50 px-3 py-1 text-xs text-accent-700 dark:bg-accent-500/10 dark:text-accent-300">
            {t('runs.childrenOf', { id: parent.slice(0, 8) })}
            <button type="button" aria-label={t('runs.clearParent')} onClick={() => patch({ parent: null })}>
              <X className="h-3 w-3" aria-hidden />
            </button>
          </span>
        )}
      </div>

      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex flex-wrap items-end gap-3">
          <ColumnChooser columns={columns} keys={keys} onChange={setColumns} label={colLabel} />
          <label className="field">
            <span className="muted small">
              <WithHelp id="runs.trackingGroupBy">{t('runs.groupBy')}</WithHelp>
            </span>
            <select
              className="input"
              value={groupBy}
              onChange={(e) => {
                setGroupBy(e.target.value);
                setCollapsed(new Set());
              }}
            >
              <option value="">{t('runs.noGrouping')}</option>
              {keys.params.map((k) => (
                <option key={`p${k}`} value={`params.${k}`}>
                  {t('runs.groupParam', { key: k })}
                </option>
              ))}
              {keys.tags.map((k) => (
                <option key={`t${k}`} value={`tags.${k}`}>
                  {t('runs.groupTag', { key: k })}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {picked.length > 0 && <span className="text-sm text-ink-500">{t('runs.selected', { count: picked.length })}</span>}
          {canCompare ? (
            <Link
              className="btn-secondary inline-flex items-center gap-1.5"
              to={`${base}/tracking/compare?runs=${picked.join(',')}`}
            >
              <GitCompare className="h-4 w-4" aria-hidden />
              {t('runs.compare', { count: picked.length })}
            </Link>
          ) : (
            <Button
              icon={GitCompare}
              disabled
              title={picked.length > MAX_COMPARE ? t('runs.compareMax', { max: MAX_COMPARE }) : t('runs.compareHint', { max: MAX_COMPARE })}
            >
              {t('runs.compare', { count: picked.length })}
            </Button>
          )}
          {canEdit && view === 'active' && (
            <Button icon={Trash2} disabled={picked.length === 0} onClick={() => setConfirm('delete')}>
              {t('runs.delete')}
            </Button>
          )}
          {canEdit && view === 'deleted' && (
            <Button icon={RotateCcw} disabled={picked.length === 0} onClick={() => setConfirm('restore')}>
              {t('runs.restore')}
            </Button>
          )}
        </div>
      </div>

      {search.isLoading && <p className="text-sm text-ink-500">{t('runs.loading')}</p>}
      {search.isError && !invalid && <RetryErrorCard error={search.error} onRetry={() => void search.refetch()} />}
      {search.data && runs.length === 0 && (
        <div className="rounded-xl border border-dashed border-ink-300 p-8 text-center dark:border-ink-700">
          <p className="text-sm font-semibold">
            {filter || statuses.length ? t('runs.noMatchTitle') : view === 'deleted' ? t('runs.noDeletedTitle') : t('runs.emptyTitle')}
          </p>
          <p className="mt-1 text-sm text-ink-500">
            {filter || statuses.length ? t('runs.noMatchBody') : view === 'deleted' ? t('runs.noDeletedBody') : t('runs.emptyBody')}
          </p>
        </div>
      )}
      {runs.length > 0 && (
        <div className="card overflow-hidden p-0">
          <div className={`overflow-x-auto ${search.isPlaceholderData ? 'opacity-60' : ''}`}>
            <table className="w-full text-sm">
              <thead className="border-b border-ink-200 bg-white text-ink-500 dark:border-ink-800 dark:bg-ink-900">
                <tr>
                  <HeadCell id={NAME_COLUMN} sort={sort} onSort={setSort} sticky label={colLabel(NAME_COLUMN)} />
                  {columns.map((c) => (
                    <HeadCell key={c} id={c} sort={sort} onSort={setSort} label={colLabel(c)} />
                  ))}
                </tr>
              </thead>
              <tbody>
                {groups
                  ? groups.map((g) => (
                      <GroupRows
                        key={g.key}
                        label={g.key === '' ? t('runs.noValue') : g.key}
                        count={g.runs.length}
                        mean={g.mean}
                        meanLabel={meanId ? colLabel(meanId) : null}
                        open={!collapsed.has(g.key)}
                        onToggle={() => flip(collapsed, setCollapsed, g.key)}
                        colSpan={colSpan}
                      >
                        {g.runs.map((r) => (
                          <RunRows key={r.id} run={r} depth={0} {...rowProps} />
                        ))}
                      </GroupRows>
                    ))
                  : runs.map((r) => <RunRows key={r.id} run={r} depth={0} {...rowProps} />)}
              </tbody>
            </table>
          </div>
        </div>
      )}
      {runs.length > 0 && (
        <div className="flex flex-wrap items-center gap-3 text-sm text-ink-500">
          <span>{total != null ? t('runs.shownOf', { shown: runs.length, total }) : t('runs.shown', { shown: runs.length })}</span>
          {search.hasNextPage && (
            <Button disabled={search.isFetchingNextPage} onClick={() => void search.fetchNextPage()}>
              {search.isFetchingNextPage ? t('runs.loading') : t('runs.loadMore')}
            </Button>
          )}
        </div>
      )}

      <ConfirmDialog
        open={confirm !== null}
        title={confirm === 'delete' ? t('runs.deleteTitle', { count: picked.length }) : t('runs.restoreTitle', { count: picked.length })}
        body={confirm === 'delete' ? t('runs.deleteBody') : t('runs.restoreBody')}
        confirmLabel={confirm === 'delete' ? t('runs.delete') : t('runs.restore')}
        danger={confirm === 'delete'}
        pending={bulk.isPending}
        error={bulk.isError ? errorMessage(bulk.error) : undefined}
        onConfirm={() => confirm && bulk.mutate(confirm)}
        onClose={() => {
          setConfirm(null);
          bulk.reset();
        }}
      />
    </div>
  );
}

function Chip({ on, onClick, children }: { on: boolean; onClick: () => void; children: string }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onClick}
      className={`rounded-full border px-3 py-1 text-xs ${
        on
          ? 'border-accent-600 bg-accent-50 text-accent-700 dark:bg-accent-500/10 dark:text-accent-300'
          : 'border-ink-200 text-ink-600 hover:bg-ink-50 dark:border-ink-700 dark:text-ink-300 dark:hover:bg-ink-800'
      }`}
    >
      {children}
    </button>
  );
}

function HeadCell({
  id,
  sort,
  onSort,
  label,
  sticky = false,
}: {
  id: string;
  sort: SortState | null;
  onSort: (s: SortState | null) => void;
  label: string;
  sticky?: boolean;
}) {
  const { t } = useTranslation('tracking');
  const active = sort?.id === id ? sort : null;
  return (
    <th
      scope="col"
      aria-sort={active ? (active.dir === 'asc' ? 'ascending' : 'descending') : 'none'}
      className={`whitespace-nowrap px-3 py-2 text-left font-medium ${
        sticky ? 'sticky left-0 z-10 min-w-[11rem] bg-white dark:bg-ink-900' : ''
      }`}
    >
      <button
        type="button"
        className="inline-flex items-center gap-1 hover:text-ink-900 dark:hover:text-ink-100"
        onClick={() => onSort(nextSort(sort, id))}
        title={t('runs.sortBy', { name: label })}
      >
        {label}
        {active && (active.dir === 'asc' ? <ArrowUp className="h-3 w-3" aria-hidden /> : <ArrowDown className="h-3 w-3" aria-hidden />)}
      </button>
    </th>
  );
}

function GroupRows({
  label,
  count,
  mean,
  meanLabel,
  open,
  onToggle,
  colSpan,
  children,
}: {
  label: string;
  count: number;
  mean: number | null;
  meanLabel: string | null;
  open: boolean;
  onToggle: () => void;
  colSpan: number;
  children: ReactNode;
}) {
  const { t } = useTranslation('tracking');
  return (
    <>
      <tr className="border-b border-ink-200 bg-ink-50 dark:border-ink-800 dark:bg-ink-800/50">
        <td colSpan={colSpan} className="px-3 py-1.5">
          <button type="button" aria-expanded={open} onClick={onToggle} className="inline-flex flex-wrap items-center gap-2 font-medium">
            {open ? <ChevronDown className="h-4 w-4" aria-hidden /> : <ChevronRight className="h-4 w-4" aria-hidden />}
            <span className="font-mono text-xs">{label}</span>
            <span className="font-normal text-ink-500">{t('runs.groupCount', { count })}</span>
            {mean != null && meanLabel && (
              <span className="font-normal text-ink-500">{t('runs.groupMean', { metric: meanLabel, value: formatDecimal(mean, 4) })}</span>
            )}
          </button>
        </td>
      </tr>
      {open && children}
    </>
  );
}

interface RowShared {
  columns: string[];
  picked: string[];
  onPick: (id: string) => void;
  expanded: Set<string>;
  onExpand: (id: string) => void;
  scope: Pick<TrackingSearchRequest, 'experiment_ids' | 'project_id' | 'view'>;
}

function RunRows({ run, depth, ...s }: { run: TrackingSearchRun; depth: number } & RowShared) {
  const { t } = useTranslation('tracking');
  const open = s.expanded.has(run.id);
  const title = run.name || t('runs.untitled', { id: run.id.slice(0, 8) });
  const canNest = depth === 0 && (run.children === undefined || run.children > 0);
  return (
    <>
      <tr className="border-b border-ink-100 last:border-0 dark:border-ink-800">
        <td className="sticky left-0 z-10 bg-white px-3 py-2 dark:bg-ink-900">
          <div className="flex items-center gap-2" style={{ paddingLeft: depth * 16 }}>
            <input
              type="checkbox"
              checked={s.picked.includes(run.id)}
              onChange={() => s.onPick(run.id)}
              aria-label={t('runs.select', { name: title })}
            />
            {canNest ? (
              <button
                type="button"
                aria-expanded={open}
                aria-label={open ? t('runs.collapseNested', { name: title }) : t('runs.expandNested', { name: title })}
                onClick={() => s.onExpand(run.id)}
                className="text-ink-500 hover:text-ink-900 dark:hover:text-ink-100"
              >
                {open ? <ChevronDown className="h-4 w-4" aria-hidden /> : <ChevronRight className="h-4 w-4" aria-hidden />}
              </button>
            ) : (
              <span className="inline-block w-4" />
            )}
            <Link
              to={`/runs/${run.id}`}
              title={run.id}
              className="max-w-[14rem] truncate font-medium text-accent-600 hover:underline dark:text-accent-400"
            >
              {title}
            </Link>
          </div>
        </td>
        {s.columns.map((c) => (
          <td key={c} className="whitespace-nowrap px-3 py-2 tabular-nums">
            <Cell run={run} id={c} />
          </td>
        ))}
      </tr>
      {open && depth === 0 && <ChildRows parent={run} {...s} />}
    </>
  );
}

function ChildRows({ parent, ...s }: { parent: TrackingSearchRun } & RowShared) {
  const { t } = useTranslation('tracking');
  const kids = useQuery({
    queryKey: ['tracking-children', parent.id, s.scope],
    queryFn: () => trackingV2Api.children(parent.id, s.scope),
  });
  const span = s.columns.length + 1;
  if (kids.isLoading)
    return (
      <tr>
        <td colSpan={span} className="px-6 py-2 text-xs text-ink-500">
          {t('runs.loading')}
        </td>
      </tr>
    );
  if (kids.isError)
    return (
      <tr>
        <td colSpan={span} role="alert" className="px-6 py-2 text-xs text-danger-600 dark:text-danger-400">
          {errorMessage(kids.error)}
        </td>
      </tr>
    );
  const list = kids.data?.runs ?? [];
  if (list.length === 0)
    return (
      <tr>
        <td colSpan={span} className="px-6 py-2 text-xs text-ink-500">
          {t('runs.noNested')}
        </td>
      </tr>
    );
  return (
    <>
      {list.map((r) => (
        <RunRows key={r.id} run={r} depth={1} {...s} />
      ))}
    </>
  );
}

function Cell({ run, id }: { run: TrackingSearchRun; id: string }) {
  const v = cellValue(run, id);
  const { group, key } = splitColumn(id);
  if (v === undefined || v === null || v === '') return <span className="text-ink-400">{EMPTY_VALUE}</span>;
  if (group === 'attributes') {
    if (key === 'status') return <RunStatusPill status={String(v)} />;
    if (key === 'start_time') return <>{formatDateTime(String(v))}</>;
    if (key === 'duration') return <>{formatDuration(Number(v))}</>;
    if (key === 'run_id') return <span className="font-mono text-xs">{String(v).slice(0, 8)}</span>;
  }
  if (group === 'metrics') return <>{formatDecimal(Number(v), 4)}</>;
  return <span className="font-mono text-xs">{String(v)}</span>;
}

function ColumnChooser({
  columns,
  keys,
  onChange,
  label,
}: {
  columns: string[];
  keys: { params: string[]; metrics: string[]; tags: string[] };
  onChange: (c: string[]) => void;
  label: (id: string) => string;
}) {
  const { t } = useTranslation('tracking');
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState('');
  const sections: { group: 'attributes' | 'params' | 'metrics' | 'tags'; keys: string[] }[] = [
    { group: 'attributes', keys: [...ATTRIBUTE_COLUMNS] },
    { group: 'metrics', keys: keys.metrics },
    { group: 'params', keys: keys.params },
    { group: 'tags', keys: keys.tags },
  ];
  const flip = (id: string) => onChange(columns.includes(id) ? columns.filter((c) => c !== id) : [...columns, id]);
  return (
    <div className="relative">
      <span className="inline-flex items-center gap-1">
        <Button icon={Columns3} aria-expanded={open} onClick={() => setOpen((o) => !o)}>
          {t('runs.columns', { count: columns.length })}
        </Button>
        <HelpTip id="runs.trackingColumnChooser" />
      </span>
      {open && (
        <div
          role="group"
          aria-label={t('runs.columnChooser')}
          className="absolute left-0 z-30 mt-1 max-h-80 w-72 max-w-[calc(100vw-2rem)] space-y-2 overflow-y-auto rounded-xl border border-ink-200 bg-white p-3 shadow-lg dark:border-ink-700 dark:bg-ink-900"
        >
          <input
            className="input"
            type="search"
            value={q}
            placeholder={t('runs.findColumn')}
            aria-label={t('runs.findColumn')}
            onChange={(e) => setQ(e.target.value)}
          />
          {sections.map((sec) => {
            const shown = sec.keys.filter((k) => k.toLowerCase().includes(q.toLowerCase()) || label(`${sec.group}.${k}`).toLowerCase().includes(q.toLowerCase()));
            if (shown.length === 0) return null;
            return (
              <fieldset key={sec.group} className="space-y-1">
                <legend className="text-xs font-semibold uppercase text-ink-500">{t(`runs.groups.${sec.group}`)}</legend>
                {shown.map((k) => {
                  const id = `${sec.group}.${k}`;
                  return (
                    <label key={id} className="flex items-center gap-2 text-sm">
                      <input type="checkbox" checked={columns.includes(id)} onChange={() => flip(id)} />
                      <span className="truncate font-mono text-xs" title={columnField(id)}>
                        {label(id)}
                      </span>
                    </label>
                  );
                })}
              </fieldset>
            );
          })}
        </div>
      )}
    </div>
  );
}
