/**
 * Data Profile / EDA dashboard — `/workspaces/:wsId/datasets/:dataSourceId/profile`.
 *
 * One-stop interactive overview of any uploaded CSV. The whole dashboard is
 * fed by a single `GET /data-sources/:id/profile` call (rich JSON: shape +
 * per-column stats + histograms + correlations + warnings + sample rows),
 * so initial render is one round-trip and all tabs are instant after that.
 *
 * Layout:
 *   [breadcrumb · h1 · upload date]
 *   [KPI strip: Rows · Cols · Missing% · Duplicates · Memory · Numeric · Categorical · DateTime]
 *   [Tabs: Overview | Columns | Correlations | Missing | Quality | Sample]
 *
 * Each tab is self-contained — Overview shows the at-a-glance summary,
 * Columns is the deep-dive (search + per-column histograms / value counts),
 * Correlations shows the heatmap, Missing breaks down null patterns, Quality
 * surfaces warnings, Sample shows the head() with type chips.
 */

import { Fragment, useMemo } from 'react';
import { ArrowDown, ArrowUp, ChevronDown, ChevronRight } from 'lucide-react';
import { useQuery } from '@tanstack/react-query';
import { useParams, useSearchParams } from 'react-router-dom';
import { LazyPlot as Plot } from '@/components/LazyPlot';
import { useTranslation } from 'react-i18next';
import { dataSourcesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { PageHeader } from '@/components/ui/PageHeader';
import { DataValidationPanel } from '@/components/DataValidationPanel';
import { DataVersionsPanel } from '@/components/DataVersionsPanel';
import { Tabs } from '@/components/ui/Tabs';
import { useUrlState } from '@/nav/useUrlState';
import { useUrlTab } from '@/nav/useUrlTab';
import { usePlotlyTheme } from '@/hooks/usePlotlyTheme';
import { Card } from '@/components/ui/Card';
import { WithHelp } from '@/components/ui/HelpTip';
import type { HelpId } from '@/components/ui/HelpTip';

import { AskDataPanel } from '@/components/AskDataPanel';
import { LabelExtractPanel } from '@/components/LabelExtractPanel';
import { CreateExperimentCta } from '@/components/CreateExperimentCta';
import { TextClassifyCard } from '@/components/text/TextClassifyCard';
import { DriversPanel } from '@/components/drivers/DriversPanel';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { DataQualityPanel } from '@/components/DataQualityPanel';
import { DataDoctor } from '@/components/doctor/DataDoctor';
import { ContractCheckCard } from '@/components/contracts/ContractCheckCard';
import { LargeDataCard } from '@/components/scale/LargeDataCard';
import { warningKindLabel, warningText } from '@/components/dataQuality.helpers';
import {
  EMPTY_VALUE,
  formatBytes,
  formatFixed,
  formatInteger,
  formatNumber,
  formatPercent,
} from '@/i18n/format';
import type {
  DatasetColumn,
  DatasetColumnKind,
  DatasetProfile,
} from '@/api/endpoints';

type Tab =
  | 'overview'
  | 'columns'
  | 'correlations'
  | 'missing'
  | 'quality'
  | 'sample'
  | 'ask'
  | 'extract'
  | 'why'
  | 'checks'
  | 'versions';

// ─── Helpers ────────────────────────────────────────────────────

function fmtNum(n: number, digits = 4): string {
  if (!Number.isFinite(n)) return EMPTY_VALUE;
  if (Math.abs(n) >= 10000) return formatNumber(n);
  if (Number.isInteger(n)) return formatInteger(n);
  return formatFixed(n, digits);
}

function formatPct(n: number): string {
  if (!Number.isFinite(n)) return EMPTY_VALUE;
  if (n === 0) return formatPercent(0, 0);
  if (n < 0.001) return `<${formatPercent(0.001, 1)}`;
  const digits = n < 0.01 ? 2 : 1;
  return formatNumber(n, { style: 'percent', minimumFractionDigits: digits, maximumFractionDigits: digits });
}

const KIND_STYLE: Record<DatasetColumnKind, { chip: string; dot: string }> = {
  numeric: {
    chip: 'bg-sky-50 text-sky-700 dark:bg-sky-500/15 dark:text-sky-300',
    dot: 'bg-sky-500',
  },
  categorical: {
    chip: 'bg-violet-50 text-violet-700 dark:bg-violet-500/15 dark:text-violet-300',
    dot: 'bg-violet-500',
  },
  datetime: {
    chip: 'bg-cyan-50 text-cyan-700 dark:bg-cyan-500/15 dark:text-cyan-300',
    dot: 'bg-cyan-500',
  },
  boolean: {
    chip: 'bg-amber-50 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300',
    dot: 'bg-amber-500',
  },
  text: {
    chip: 'bg-fuchsia-50 text-fuchsia-700 dark:bg-fuchsia-500/15 dark:text-fuchsia-300',
    dot: 'bg-fuchsia-500',
  },
};

const SEVERITY_STYLE: Record<string, string> = {
  info: 'bg-sky-50 text-sky-700 dark:bg-sky-500/15 dark:text-sky-300',
  warn: 'bg-amber-50 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300',
  error: 'bg-danger-50 text-danger-700 dark:bg-danger-500/15 dark:text-danger-300',
};

// ─── Page ───────────────────────────────────────────────────────

export function DataProfile() {
  const { wsId = '', dataSourceId = '' } = useParams<{
    wsId: string;
    dataSourceId: string;
  }>();
  const { t } = useTranslation('data');
  const access = useWorkspaceAccess(wsId);
  // "Why it changed" opened from a link with the number and date already named.
  const [search] = useSearchParams();
  const prefer = { metric: search.get('metric') ?? undefined, date: search.get('date') ?? undefined };

  const ds = useQuery({
    queryKey: ['data-source', dataSourceId],
    queryFn: () => dataSourcesApi.get(dataSourceId),
    enabled: !!dataSourceId,
  });

  const profile = useQuery({
    queryKey: ['datasets', dataSourceId, 'profile'],
    queryFn: () => dataSourcesApi.profile(dataSourceId, 25),
    enabled: !!dataSourceId,
    staleTime: 60_000,
    retry: false,
  });

  const urlTab = useUrlTab<Tab>({
    tabs: [
      { value: 'overview', label: t('profile.tabs.overview') },
      { value: 'columns', label: t('profile.tabs.columns'), badge: profile.data?.columns.length },
      {
        value: 'correlations',
        label: t('profile.tabs.correlations'),
        badge: profile.data?.correlations?.columns.length,
      },
      { value: 'missing', label: t('profile.tabs.missing') },
      { value: 'quality', label: t('profile.tabs.quality'), badge: profile.data?.warnings.length },
      { value: 'sample', label: t('profile.tabs.sample') },
      { value: 'ask', label: t('profile.tabs.ask') },
      { value: 'extract', label: t('profile.tabs.extract') },
      { value: 'why', label: t('profile.tabs.why') },
      { value: 'checks', label: t('profile.tabs.checks') },
      { value: 'versions', label: t('profile.tabs.versions') },
    ],
    'aria-label': t('profile.sectionsAria'),
  });
  const tab = urlTab.value;

  return (
    <div className="space-y-8">
      <PageHeader
        title={ds.data?.name ?? t('profile.title')}
        meta={ds.data?.description ? <span data-i18n-ignore>{ds.data.description}</span> : undefined}
        tabs={profile.data ? <Tabs {...urlTab.tabsProps} /> : undefined}
        actions={wsId && dataSourceId ? <CreateExperimentCta wsId={wsId} dataSourceId={dataSourceId} /> : undefined}
      />

      {profile.isPending && (
        <Card>
          <p className="text-sm text-ink-500">{t('profile.loading')}</p>
        </Card>
      )}
      {profile.error && (
        <Card>
          <p role="alert" className="text-sm text-red-600 dark:text-red-400">{errorMessage(profile.error)}</p>
          <button type="button" className="btn-secondary mt-2" onClick={() => void profile.refetch()}>
            {t('datasets.retry')}
          </button>
        </Card>
      )}

      {profile.data && (
        <>
          <KpiStrip profile={profile.data} />

          <DataDoctor dataSourceId={dataSourceId} target={profile.data.target ?? null} />
          <ContractCheckCard dataSourceId={dataSourceId} columns={profile.data.columns} />
          <LargeDataCard dataSourceId={dataSourceId} canWrite={access.canWrite} target={profile.data.target ?? null} task={profile.data.suggested_task?.task ?? null} />
          {wsId && ds.data?.kind === 'csv_upload' && (
            <TextClassifyCard wsId={wsId} sourceId={dataSourceId} profile={profile.data} />
          )}

          <section>
            <div {...urlTab.panelProps}>
            {tab === 'overview' && <OverviewTab profile={profile.data} onSeeColumns={() => urlTab.setValue('columns')} />}
            {tab === 'columns' && <ColumnsTab profile={profile.data} />}
            {tab === 'correlations' && <CorrelationsTab profile={profile.data} />}
            {tab === 'missing' && <MissingTab profile={profile.data} />}
            {tab === 'quality' && <QualityTab profile={profile.data} />}
            {tab === 'sample' && <SampleTab profile={profile.data} />}
            {tab === 'ask' && <AskDataPanel dataSourceId={dataSourceId} />}
            {tab === 'extract' && <LabelExtractPanel dataSourceId={dataSourceId} />}
            {tab === 'why' && <DriversPanel wsId={wsId} dataSourceId={dataSourceId} canWrite={access.canWrite} prefer={prefer} />}
            {tab === 'checks' && <DataValidationPanel dataSourceId={dataSourceId} canWrite={access.canWrite} />}
            {tab === 'versions' && <DataVersionsPanel dataSourceId={dataSourceId} />}
            </div>
          </section>
        </>
      )}
    </div>
  );
}

// ─── KPI strip ───────────────────────────────────────────────

function KpiStrip({ profile }: { profile: DatasetProfile }) {
  const { t } = useTranslation('data');
  const tc = profile.type_counts;
  const tiles: { label: string; value: string; hint?: string; help?: HelpId }[] = [
    ...(profile.quality
      ? [
          {
            label: t('profile.kpi.quality'),
            help: 'data.qualityScore' as const,
            value: formatInteger(profile.quality.score),
            hint: t('profile.kpi.gradeHint', { grade: profile.quality.grade }),
          },
        ]
      : []),
    { label: t('profile.kpi.rows'), value: formatInteger(profile.shape.rows) },
    { label: t('profile.kpi.columns'), value: formatInteger(profile.shape.cols) },
    {
      label: t('profile.kpi.missing'),
      help: 'terms.missingValues' as const,
      value: formatPct(profile.missing_pct),
      hint: t('profile.kpi.cellsHint', {
        count: profile.missing_total,
        n: formatInteger(profile.missing_total),
      }),
    },
    {
      label: t('profile.kpi.duplicates'),
      help: 'terms.duplicateRows' as const,
      value: formatInteger(profile.duplicates),
      hint: profile.duplicates ? t('profile.kpi.duplicatesHint') : t('profile.kpi.cleanHint'),
    },
    { label: t('profile.kpi.memory'), value: formatBytes(profile.memory_bytes), help: 'data.memory' as const },
    { label: t('profile.kpi.numeric'), value: formatInteger(tc.numeric ?? 0) },
    { label: t('profile.kpi.categorical'), value: formatInteger((tc.categorical ?? 0) + (tc.text ?? 0)) },
    { label: t('profile.kpi.datetime'), value: formatInteger(tc.datetime ?? 0) },
  ];
  return (
    <div
      className="grid gap-3"
      style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))' }}
    >
      {tiles.map((tile) => (
        <div
          key={tile.label}
          className="rounded-xl border border-[#ececef] dark:border-ink-800 bg-white dark:bg-ink-900 px-4 py-3"
        >
          <div className="text-xs font-medium text-ink-500 uppercase tracking-wider">
            {tile.help ? <WithHelp id={tile.help}>{tile.label}</WithHelp> : tile.label}
          </div>
          <div className="mt-1 text-2xl font-semibold text-ink-900 dark:text-ink-50 tabular-nums">
            {tile.value}
          </div>
          {tile.hint && <div className="mt-0.5 text-[10px] text-ink-500 dark:text-ink-400">{tile.hint}</div>}
        </div>
      ))}
    </div>
  );
}

// ─── Overview tab ────────────────────────────────────────────

function OverviewTab({
  profile,
  onSeeColumns,
}: {
  profile: DatasetProfile;
  onSeeColumns: () => void;
}) {
  const { t } = useTranslation('data');
  const totalCols = profile.shape.cols;
  const tc = profile.type_counts;
  const typeRows: { kind: DatasetColumnKind; count: number; pct: number }[] = (
    [
      { kind: 'numeric', count: tc.numeric ?? 0, pct: 0 },
      { kind: 'categorical', count: tc.categorical ?? 0, pct: 0 },
      { kind: 'text', count: tc.text ?? 0, pct: 0 },
      { kind: 'datetime', count: tc.datetime ?? 0, pct: 0 },
      { kind: 'boolean', count: tc.boolean ?? 0, pct: 0 },
    ] as { kind: DatasetColumnKind; count: number; pct: number }[]
  )
    .map((r) => ({ ...r, pct: r.count / Math.max(1, totalCols) }))
    .filter((r) => r.count > 0);

  const topMissing = useMemo(
    () =>
      [...profile.columns]
        .filter((c) => c.missing > 0)
        .sort((a, b) => b.missing_pct - a.missing_pct)
        .slice(0, 5),
    [profile.columns],
  );

  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
      <section className="lg:col-span-2 space-y-4">
        <div className="card">
          <h2 className="text-sm font-semibold text-ink-900 dark:text-ink-50 mb-3">
            <WithHelp id="data.columnTypes">{t('profile.columnTypes')}</WithHelp>
          </h2>
          <div className="space-y-2.5">
            {typeRows.map((r) => (
              <div key={r.kind} className="flex items-center gap-3">
                <span className={`inline-block h-2 w-2 rounded-full ${KIND_STYLE[r.kind].dot}`} />
                <span className="text-sm text-ink-900 dark:text-ink-50 capitalize w-28 flex-shrink-0">
                  {t(`kinds.${r.kind}`)}
                </span>
                <div className="flex-1 h-2 rounded-full bg-ink-100 dark:bg-ink-800 overflow-hidden">
                  <div
                    className={`h-full ${KIND_STYLE[r.kind].dot}`}
                    style={{ width: `${Math.max(2, r.pct * 100)}%` }}
                  />
                </div>
                <span className="text-xs font-mono text-ink-500 tabular-nums w-20 text-right">
                  {formatInteger(r.count)} · {formatPct(r.pct)}
                </span>
              </div>
            ))}
          </div>
        </div>

        {topMissing.length > 0 && (
          <div className="card">
            <div className="flex items-baseline justify-between mb-3">
              <h2 className="text-sm font-semibold text-ink-900 dark:text-ink-50">
                {t('profile.topMissing')}
              </h2>
              <button
                type="button"
                onClick={onSeeColumns}
                className="text-xs text-accent-600 hover:underline"
              >
                {t('profile.seeAll')}
              </button>
            </div>
            <div className="space-y-2.5">
              {topMissing.map((c) => (
                <div key={c.name} className="flex items-center gap-3">
                  <span
                    className="text-sm font-mono text-ink-700 dark:text-ink-300 truncate w-40 flex-shrink-0"
                    data-i18n-ignore
                  >
                    {c.name}
                  </span>
                  <div className="flex-1 h-2 rounded-full bg-ink-100 dark:bg-ink-800 overflow-hidden">
                    <div
                      className="h-full bg-amber-500"
                      style={{ width: `${Math.max(2, c.missing_pct * 100)}%` }}
                    />
                  </div>
                  <span className="text-xs font-mono text-ink-500 tabular-nums w-24 text-right">
                    {formatInteger(c.missing)} · {formatPct(c.missing_pct)}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}
      </section>

      <section className="space-y-4">
        <WarningsCard warnings={profile.warnings} compact />
        {profile.correlations && profile.correlations.columns.length >= 2 && (
          <TopCorrelations correlations={profile.correlations} max={5} />
        )}
      </section>
    </div>
  );
}

// ─── Columns tab ─────────────────────────────────────────────

type ColumnSortKey = 'name' | 'kind' | 'missing_pct' | 'unique';
const SORT_KEYS: readonly ColumnSortKey[] = ['name', 'kind', 'missing_pct', 'unique'];
const KIND_FILTERS = ['all', 'numeric', 'categorical', 'text', 'datetime', 'boolean'] as const;

function ColumnsTab({ profile }: { profile: DatasetProfile }) {
  const { t } = useTranslation('data');
  // Search, type filter, sort and the open column live in the URL (kept on coming back).
  const { params, patch } = useUrlState();
  const search = params.get('q') ?? '';
  const setSearch = (q: string) => patch({ q });
  const expanded = params.get('col');
  const setExpanded = (col: string | null) => patch({ col });
  const kindParam = params.get('kind');
  const kindFilter = KIND_FILTERS.find((k) => k === kindParam) ?? 'all';
  const setKindFilter = (k: DatasetColumnKind | 'all') => patch({ kind: k === 'all' ? null : k });
  const sortParam = params.get('sort') ?? '';
  const sort = useMemo(() => {
    const desc = sortParam.startsWith('-');
    const key = SORT_KEYS.find((k) => k === sortParam.replace(/^-/, ''));
    return { key: key ?? ('name' as const), dir: key && desc ? ('desc' as const) : ('asc' as const) };
  }, [sortParam]);

  const rows = useMemo(() => {
    const q = search.trim().toLowerCase();
    const filtered = profile.columns.filter((c) => {
      if (kindFilter !== 'all' && c.kind !== kindFilter) return false;
      return !q || c.name.toLowerCase().includes(q);
    });
    const sign = sort.dir === 'asc' ? 1 : -1;
    return [...filtered].sort((a, b) => {
      const av = a[sort.key];
      const bv = b[sort.key];
      if (typeof av === 'number' && typeof bv === 'number') return (av - bv) * sign;
      return String(av).localeCompare(String(bv)) * sign;
    });
  }, [profile.columns, search, kindFilter, sort]);

  const toggleSort = (key: ColumnSortKey) =>
    patch({ sort: sort.key === key && sort.dir === 'asc' ? `-${key}` : key });

  const header = (key: ColumnSortKey, label: string, align = 'text-left') => (
    <th
      scope="col"
      aria-sort={
        sort.key === key ? (sort.dir === 'asc' ? 'ascending' : 'descending') : 'none'
      }
      className={`px-3 py-2 ${align} font-semibold`}
    >
      <button
        type="button"
        onClick={() => toggleSort(key)}
        className="inline-flex items-center gap-1 uppercase tracking-wide hover:text-ink-900 dark:hover:text-ink-50"
      >
        {label}
        {sort.key === key ? (
          sort.dir === 'asc' ? (
            <ArrowUp size={11} aria-hidden />
          ) : (
            <ArrowDown size={11} aria-hidden />
          )
        ) : null}
      </button>
    </th>
  );

  return (
    <div className="card p-0 overflow-hidden flex flex-col" style={{ maxHeight: '72vh' }}>
      <div className="p-3 border-b border-ink-200 dark:border-ink-800 flex flex-wrap items-center gap-2 shrink-0">
        <input
          className="input text-sm max-w-xs"
          placeholder={t('profile.searchPlaceholder')}
          aria-label={t('profile.searchAria')}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <div className="flex flex-wrap gap-1">
          {KIND_FILTERS.map(
            (k) => (
              <button
                key={k}
                type="button"
                onClick={() => setKindFilter(k)}
                className={`px-2 py-0.5 rounded-full text-[11px] font-medium ${
                  kindFilter === k
                    ? 'bg-ink-900 text-white dark:bg-white dark:text-ink-900'
                    : 'bg-ink-100 text-ink-600 dark:bg-ink-800 dark:text-ink-400'
                }`}
              >
                {k === 'all' ? t('profile.kindAll') : t(`kinds.${k}`)}
              </button>
            ),
          )}
        </div>
        <span className="ml-auto text-xs text-ink-500">
          {t('profile.columnsShown', {
            count: profile.columns.length,
            shown: formatInteger(rows.length),
            total: formatInteger(profile.columns.length),
          })}
        </span>
      </div>
      <div className="overflow-auto flex-1 min-h-0">
        <table className="w-full text-sm">
          <thead className="sticky top-0 z-10 bg-white dark:bg-ink-900 text-[11px] text-ink-500 border-b border-ink-200 dark:border-ink-800">
            <tr>
              <th scope="col" className="w-8 px-2 py-2">
                <span className="sr-only">{t('profile.expandHeader')}</span>
              </th>
              {header('name', t('profile.colColumn'))}
              {header('kind', t('profile.colType'))}
              {header('missing_pct', t('profile.colMissing'), 'text-right')}
              {header('unique', t('profile.colUnique'), 'text-right')}
            </tr>
          </thead>
          <tbody className="divide-y divide-ink-200 dark:divide-ink-800">
            {rows.map((c) => {
              const open = expanded === c.name;
              return (
                <Fragment key={c.name}>
                  <tr
                    className="hover:bg-ink-50 dark:hover:bg-ink-950/40 cursor-pointer"
                    onClick={() => setExpanded(open ? null : c.name)}
                  >
                    <td className="px-2 py-1.5">
                      <button
                        type="button"
                        aria-expanded={open}
                        aria-label={
                          open
                            ? t('profile.collapseAria', { name: c.name })
                            : t('profile.expandAria', { name: c.name })
                        }
                        onClick={(e) => {
                          e.stopPropagation();
                          setExpanded(open ? null : c.name);
                        }}
                        className="h-5 w-5 flex items-center justify-center text-ink-500"
                      >
                        {open ? (
                          <ChevronDown size={14} aria-hidden />
                        ) : (
                          <ChevronRight size={14} aria-hidden />
                        )}
                      </button>
                    </td>
                    <td
                      className="px-3 py-1.5 font-mono text-ink-900 dark:text-ink-50 truncate max-w-[18rem]"
                      data-i18n-ignore
                    >
                      {c.name}
                    </td>
                    <td className="px-3 py-1.5">
                      <span className={`pill text-[10px] ${KIND_STYLE[c.kind].chip}`}>
                        {t(`kinds.${c.kind}`)}
                      </span>
                    </td>
                    <td className="px-3 py-1.5 text-right tabular-nums text-ink-600 dark:text-ink-300">
                      {formatPct(c.missing_pct)}
                    </td>
                    <td className="px-3 py-1.5 text-right tabular-nums text-ink-600 dark:text-ink-300">
                      {formatInteger(c.unique)}
                    </td>
                  </tr>
                  {open && (
                    <tr>
                      <td colSpan={5} className="bg-ink-50/50 dark:bg-ink-950/30 p-3">
                        <ColumnDetail column={c} totalRows={profile.shape.rows} />
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
            {rows.length === 0 && (
              <tr>
                <td colSpan={5} className="px-3 py-8 text-center text-xs text-ink-500">
                  {t('profile.noMatch')}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function ColumnDetail({
  column,
  totalRows,
}: {
  column: DatasetColumn;
  totalRows: number;
}) {
  const { t } = useTranslation('data');
  const stats = column.stats ?? {};
  const isNumeric = column.kind === 'numeric';
  const isCategorical = column.kind === 'categorical' || column.kind === 'text' || column.kind === 'boolean';

  const kpis: { label: string; value: string }[] = [
    {
      label: t('profile.detail.type'),
      value: t('profile.detail.typeValue', { kind: t(`kinds.${column.kind}`), dtype: column.dtype }),
    },
    {
      label: t('profile.detail.missing'),
      value: `${formatInteger(column.missing)} (${formatPct(column.missing_pct)})`,
    },
    {
      label: t('profile.detail.unique'),
      value: `${formatInteger(column.unique)} (${formatPct(column.cardinality_pct)})`,
    },
    {
      label: t('profile.detail.filled'),
      value: t('profile.detail.filledValue', {
        filled: formatInteger(totalRows - column.missing),
        total: formatInteger(totalRows),
      }),
    },
  ];

  return (
    <div className="space-y-4">
      <div className="card">
        <div className="flex items-baseline justify-between gap-2 flex-wrap">
          <div>
            <h2 className="text-base font-semibold text-ink-900 dark:text-ink-50 font-mono" data-i18n-ignore>
              {column.name}
            </h2>
            <p className="text-xs text-ink-500 mt-0.5">
              {column.is_id_like && (
                <span className="pill-warn mr-1">
                  <WithHelp id="terms.idLikeColumn">{t('profile.detail.idLike')}</WithHelp>
                </span>
              )}
              {column.is_constant && (
                <span className="pill-warn mr-1">
                  <WithHelp id="terms.constantColumn">{t('profile.detail.constant')}</WithHelp>
                </span>
              )}
              <span className={`pill ${KIND_STYLE[column.kind].chip}`}>
                {t(`kinds.${column.kind}`)}
              </span>
            </p>
          </div>
        </div>
        <div
          className="mt-4 grid gap-2"
          style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))' }}
        >
          {kpis.map((k) => (
            <div
              key={k.label}
              className="rounded-md border border-ink-200 dark:border-ink-800 px-3 py-2"
            >
              <div className="text-[10px] uppercase tracking-wide text-ink-500">
                {k.label}
              </div>
              <div className="text-sm font-mono text-ink-900 dark:text-ink-50 mt-0.5">
                {k.value}
              </div>
            </div>
          ))}
        </div>
      </div>

      {isNumeric && column.histogram.length > 0 && (
        <div className="card">
          <h3 className="text-sm font-semibold text-ink-900 dark:text-ink-50 mb-2">
            {t('profile.detail.distribution')}
          </h3>
          <ColumnHistogram column={column} />
        </div>
      )}

      {isNumeric && column.stats && (
        <div className="card">
          <h3 className="text-sm font-semibold text-ink-900 dark:text-ink-50 mb-3">
            {t('profile.detail.statistics')}
          </h3>
          <div
            className="grid gap-3"
            style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))' }}
          >
            {(
              [
                ['min', 'profile.stats.min'],
                ['q1', 'profile.stats.q1'],
                ['median', 'profile.stats.median'],
                ['q3', 'profile.stats.q3'],
                ['max', 'profile.stats.max'],
                ['mean', 'profile.stats.mean'],
                ['std', 'profile.stats.std'],
                ['skew', 'profile.stats.skew'],
                ['kurtosis', 'profile.stats.kurtosis'],
                ['zeros_pct', 'profile.stats.zeros'],
                ['outliers_iqr', 'profile.stats.outliers'],
              ] as const
            ).map(([k, label]) => {
              const v = stats[k];
              if (v == null) return null;
              const display =
                k === 'zeros_pct' && typeof v === 'number'
                  ? formatPct(v)
                  : typeof v === 'number'
                    ? fmtNum(v)
                    : String(v);
              return (
                <div
                  key={k}
                  className="rounded-md border border-ink-200 dark:border-ink-800 px-3 py-2"
                >
                  <div className="text-[10px] uppercase tracking-wide text-ink-500">
                    {t(label)}
                  </div>
                  <div className="text-sm font-mono text-ink-900 dark:text-ink-50 mt-0.5" data-i18n-ignore>
                    {display}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {isCategorical && column.top_values.length > 0 && (
        <div className="card">
          <h3 className="text-sm font-semibold text-ink-900 dark:text-ink-50 mb-3">
            {t('profile.detail.topValues')}
          </h3>
          <div className="space-y-2">
            {column.top_values.map((v) => (
              <div key={v.value} className="flex items-center gap-3">
                <span
                  className="text-sm font-mono text-ink-700 dark:text-ink-300 truncate w-40 flex-shrink-0"
                  data-i18n-ignore
                >
                  {v.value}
                </span>
                <div className="flex-1 h-2 rounded-full bg-ink-100 dark:bg-ink-800 overflow-hidden">
                  <div
                    className={`h-full ${KIND_STYLE[column.kind].dot}`}
                    style={{ width: `${Math.max(2, v.pct * 100)}%` }}
                  />
                </div>
                <span className="text-xs font-mono text-ink-500 tabular-nums w-24 text-right">
                  {formatInteger(v.count)} · {formatPct(v.pct)}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {column.sample_values.length > 0 && (
        <div className="card">
          <h3 className="text-sm font-semibold text-ink-900 dark:text-ink-50 mb-2">
            {t('profile.detail.sampleValues')}
          </h3>
          <div className="flex flex-wrap gap-1" data-i18n-ignore>
            {column.sample_values.map((v, i) => (
              <span
                key={i}
                className="inline-flex items-center px-1.5 py-0.5 rounded bg-ink-50 dark:bg-ink-950/40 border border-ink-200 dark:border-ink-800 text-[11px] font-mono text-ink-700 dark:text-ink-300"
              >
                {String(v)}
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function ColumnHistogram({ column }: { column: DatasetColumn }) {
  const { t } = useTranslation('data');
  const plot = usePlotlyTheme();
  const x = column.histogram.map((b) => (b.bin_start + b.bin_end) / 2);
  const y = column.histogram.map((b) => b.count);
  const widths = column.histogram.map((b) => Math.max(0, b.bin_end - b.bin_start));
  const bins = column.histogram;
  // Text alternative for the chart (WCAG 1.1.1); the parent only renders
  // this when the histogram has at least one bin.
  const ariaLabel = t('profile.histogramAria', {
    count: bins.length,
    column: column.name,
    min: fmtNum(bins[0]?.bin_start ?? NaN),
    max: fmtNum(bins[bins.length - 1]?.bin_end ?? NaN),
    peak: formatInteger(Math.max(0, ...y)),
  });
  return (
    <div role="img" aria-label={ariaLabel}>
      <Plot
        data={[
          {
            type: 'bar',
            x,
            y,
            width: widths,
            marker: { color: 'rgb(56, 189, 248)' },
            hovertemplate: `${t('profile.histogramHoverRows')}<br>[%{x}]<extra></extra>`,
          },
        ]}
        layout={{
          height: 240,
          margin: { l: 36, r: 12, t: 8, b: 32 },
          bargap: 0.04,
          paper_bgcolor: 'rgba(0,0,0,0)',
          plot_bgcolor: 'rgba(0,0,0,0)',
          font: { family: plot.fontFamily, size: 11, color: plot.fontColor },
          xaxis: { gridcolor: plot.gridColor, zerolinecolor: plot.gridColor },
          yaxis: { gridcolor: plot.gridColor, zerolinecolor: plot.gridColor },
        }}
        config={{ displayModeBar: false, responsive: true }}
        style={{ width: '100%' }}
        useResizeHandler
      />
    </div>
  );
}

// ─── Correlations tab ───────────────────────────────────────

function CorrelationsTab({ profile }: { profile: DatasetProfile }) {
  const { t } = useTranslation('data');
  const plot = usePlotlyTheme();
  if (!profile.correlations || profile.correlations.columns.length < 2) {
    return (
      <p className="text-sm text-ink-500">
        {t('profile.correlationsNeedTwo')}
      </p>
    );
  }
  const { columns, matrix } = profile.correlations;

  return (
    <div className="space-y-4">
      <div className="card">
        <h2 className="text-sm font-semibold text-ink-900 dark:text-ink-50 mb-3">
          <WithHelp id="terms.correlation">{t('profile.pearson')}</WithHelp>
        </h2>
        <div role="img" aria-label={t('profile.correlationAria', { n: formatInteger(columns.length) })}>
          <Plot
            data={[
              {
                type: 'heatmap',
                x: columns,
                y: columns,
                z: matrix,
                colorscale: [
                  [0, 'rgb(220, 38, 38)'],
                  [0.5, 'rgb(245, 245, 245)'],
                  [1, 'rgb(37, 99, 235)'],
                ],
                zmin: -1,
                zmax: 1,
                hoverongaps: false,
                hovertemplate: '%{y} × %{x}<br>r = %{z:.3f}<extra></extra>',
              },
            ]}
            layout={{
              height: Math.max(360, columns.length * 26 + 80),
              margin: { l: 120, r: 16, t: 12, b: 100 },
              paper_bgcolor: 'rgba(0,0,0,0)',
              plot_bgcolor: 'rgba(0,0,0,0)',
              font: { family: plot.fontFamily, size: 11, color: plot.fontColor },
              xaxis: { tickangle: -45 },
              yaxis: { autorange: 'reversed' },
            }}
            config={{ displayModeBar: false, responsive: true }}
            style={{ width: '100%' }}
            useResizeHandler
          />
        </div>
      </div>
      <TopCorrelations correlations={profile.correlations} max={20} />
    </div>
  );
}

function TopCorrelations({
  correlations,
  max,
}: {
  correlations: { columns: string[]; matrix: number[][] };
  max: number;
}) {
  const { t } = useTranslation('data');
  const pairs = useMemo(() => {
    const out: { a: string; b: string; r: number }[] = [];
    const cols = correlations.columns;
    for (let i = 0; i < cols.length; i++) {
      for (let j = i + 1; j < cols.length; j++) {
        const r = correlations.matrix[i]?.[j] ?? 0;
        if (Math.abs(r) > 0.001) {
          out.push({ a: cols[i], b: cols[j], r });
        }
      }
    }
    return out.sort((p, q) => Math.abs(q.r) - Math.abs(p.r)).slice(0, max);
  }, [correlations, max]);

  if (pairs.length === 0) {
    return null;
  }

  return (
    <div className="card overflow-hidden p-0">
      <div className="px-4 py-3 border-b border-ink-200 dark:border-ink-800">
        <h2 className="text-sm font-semibold text-ink-900 dark:text-ink-50">
          {t('profile.strongest')}
        </h2>
      </div>
      <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="bg-white text-ink-500 dark:bg-ink-900 border-b border-ink-200 dark:border-ink-800">
          <tr>
            <th className="px-4 py-2 text-left font-medium">{t('profile.corrColA')}</th>
            <th className="px-4 py-2 text-left font-medium">{t('profile.corrColB')}</th>
            <th className="px-4 py-2 text-right font-medium tabular-nums">{t('profile.corrColR')}</th>
          </tr>
        </thead>
        <tbody data-i18n-ignore>
          {pairs.map((p) => (
            <tr
              key={`${p.a}__${p.b}`}
              className="border-t border-ink-200 dark:border-ink-800"
            >
              <td className="px-4 py-2 font-mono text-xs text-ink-700 dark:text-ink-300">
                {p.a}
              </td>
              <td className="px-4 py-2 font-mono text-xs text-ink-700 dark:text-ink-300">
                {p.b}
              </td>
              <td
                className={`px-4 py-2 text-right font-mono tabular-nums ${
                  p.r > 0
                    ? 'text-sky-600 dark:text-sky-400'
                    : 'text-rose-600 dark:text-rose-400'
                }`}
              >
                {p.r >= 0 ? '+' : ''}
                {formatFixed(p.r, 3)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
    </div>
  );
}

// ─── Missing tab ────────────────────────────────────────────

function MissingTab({ profile }: { profile: DatasetProfile }) {
  const { t } = useTranslation('data');
  const sorted = useMemo(
    () => [...profile.columns].sort((a, b) => b.missing_pct - a.missing_pct),
    [profile.columns],
  );
  const withMissing = sorted.filter((c) => c.missing > 0);

  return (
    <div className="space-y-4">
      <div
        className="grid gap-3"
        style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))' }}
      >
        <Tile
          label={t('profile.missing.totalCells')}
          value={formatInteger(profile.shape.rows * profile.shape.cols)}
        />
        <Tile label={t('profile.missing.missingCells')} value={formatInteger(profile.missing_total)} />
        <Tile label={t('profile.missing.missingPct')} value={formatPct(profile.missing_pct)} />
        <Tile
          label={t('profile.missing.columnsWithMissing')}
          value={t('profile.missing.ofTotal', {
            n: formatInteger(withMissing.length),
            total: formatInteger(profile.shape.cols),
          })}
        />
      </div>
      {withMissing.length === 0 ? (
        <div className="card text-sm text-ink-500">
          {t('profile.missing.none')}
        </div>
      ) : (
        <div className="card">
          <h2 className="text-sm font-semibold text-ink-900 dark:text-ink-50 mb-3">
            {t('profile.missing.rateTitle')}
          </h2>
          <div className="space-y-2.5">
            {withMissing.map((c) => (
              <div key={c.name} className="flex items-center gap-3">
                <span
                  className="text-sm font-mono text-ink-700 dark:text-ink-300 truncate w-48 flex-shrink-0"
                  data-i18n-ignore
                >
                  {c.name}
                </span>
                <div className="flex-1 h-2 rounded-full bg-ink-100 dark:bg-ink-800 overflow-hidden">
                  <div
                    className="h-full bg-amber-500"
                    style={{ width: `${Math.max(2, c.missing_pct * 100)}%` }}
                  />
                </div>
                <span className="text-xs font-mono text-ink-500 tabular-nums w-28 text-right">
                  {formatInteger(c.missing)} · {formatPct(c.missing_pct)}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function Tile({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl border border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 px-4 py-3">
      <div className="text-xs font-medium text-ink-500 uppercase tracking-wider">{label}</div>
      <div className="mt-1 text-2xl font-semibold text-ink-900 dark:text-ink-50 tabular-nums">
        {value}
      </div>
    </div>
  );
}

// ─── Quality tab ───────────────────────────────────────────

function QualityTab({ profile }: { profile: DatasetProfile }) {
  const { t } = useTranslation('data');
  return (
    <div className="space-y-6">
      <DataQualityPanel profile={profile} />
      <div>
        <h2 className="mb-2 text-sm font-semibold text-ink-900 dark:text-ink-50">
          {t('profile.allWarnings')}
        </h2>
        <WarningsCard warnings={profile.warnings} compact={false} />
      </div>
    </div>
  );
}

function WarningsCard({
  warnings,
  compact,
}: {
  warnings: DatasetProfile['warnings'];
  compact: boolean;
}) {
  const { t } = useTranslation('data');
  // React rules-of-hooks: hooks must run on every render in the same order.
  // Compute grouped BEFORE any conditional early return.
  const grouped = useMemo(() => {
    const out: Record<string, DatasetProfile['warnings']> = {};
    for (const w of warnings) {
      const key = w.severity;
      (out[key] ??= []).push(w);
    }
    return out;
  }, [warnings]);
  if (warnings.length === 0) {
    return (
      <Card>
        <p className="text-sm text-ink-500">{t('profile.noWarnings')}</p>
      </Card>
    );
  }
  const order: ('error' | 'warn' | 'info')[] = ['error', 'warn', 'info'];

  return (
    <div className="space-y-3">
      {order.map((sev) => {
        const list = grouped[sev];
        if (!list || list.length === 0) return null;
        return (
          <div key={sev} className="card p-0 overflow-hidden">
            <div className="px-4 py-2.5 border-b border-ink-200 dark:border-ink-800 flex items-center gap-2">
              <span className={`pill ${SEVERITY_STYLE[sev]} capitalize`}>
                {t(`quality.severity.${sev}`)}
              </span>
              <span className="text-xs text-ink-500">
                {t('profile.issues', { count: list.length, n: formatInteger(list.length) })}
              </span>
            </div>
            <ul className="divide-y divide-ink-200 dark:divide-ink-800">
              {(compact ? list.slice(0, 5) : list).map((w, i) => (
                <li key={i} className="px-4 py-2.5 flex flex-wrap items-baseline gap-x-3 gap-y-1">
                  {w.column && (
                    <span
                      className="text-xs font-mono text-ink-500 truncate flex-shrink-0 max-w-[10rem]"
                      data-i18n-ignore
                    >
                      {w.column}
                    </span>
                  )}
                  <span className="text-sm text-ink-900 dark:text-ink-50 flex-1 min-w-[12rem]">
                    {warningText(w, t)}
                  </span>
                  <span className="text-[10px] uppercase tracking-wide text-ink-500 dark:text-ink-400 flex-shrink-0">
                    {warningKindLabel(w.kind, t)}
                  </span>
                </li>
              ))}
              {compact && list.length > 5 && (
                <li className="px-4 py-2 text-[11px] text-ink-500">
                  {t('profile.moreIssues', { n: formatInteger(list.length - 5) })}
                </li>
              )}
            </ul>
          </div>
        );
      })}
    </div>
  );
}

// ─── Sample tab ────────────────────────────────────────────

function SampleTab({ profile }: { profile: DatasetProfile }) {
  const { t } = useTranslation('data');
  const cols = profile.columns;
  const rows = profile.sample;
  if (rows.length === 0) {
    return <p className="text-sm text-ink-500">{t('profile.noSample')}</p>;
  }
  return (
    <div className="card overflow-x-auto p-0">
      <table className="w-full text-sm">
        <thead className="bg-white text-ink-500 dark:bg-ink-900 border-b border-ink-200 dark:border-ink-800">
          <tr>
            <th className="px-3 py-2 text-left font-medium w-12 sticky left-0 bg-white dark:bg-ink-900">
              #
            </th>
            {cols.map((c) => (
              <th
                key={c.name}
                className="px-3 py-2 text-left font-medium whitespace-nowrap"
              >
                <div className="text-ink-900 dark:text-ink-50 font-mono text-xs" data-i18n-ignore>
                  {c.name}
                </div>
                <div className="mt-0.5">
                  <span className={`pill text-[10px] ${KIND_STYLE[c.kind].chip}`}>
                    {t(`kinds.${c.kind}`)}
                  </span>
                </div>
              </th>
            ))}
          </tr>
        </thead>
        <tbody data-i18n-ignore>
          {rows.map((row, i) => (
            <tr
              key={i}
              className="border-t border-ink-200 dark:border-ink-800"
            >
              <td className="px-3 py-2 text-xs text-ink-500 tabular-nums sticky left-0 bg-white dark:bg-ink-900">
                {i + 1}
              </td>
              {cols.map((c) => {
                const v = row[c.name];
                return (
                  <td
                    key={c.name}
                    className="px-3 py-2 font-mono text-xs text-ink-900 dark:text-ink-50 whitespace-nowrap"
                  >
                    {v == null ? (
                      <span className="text-ink-500 dark:text-ink-400 italic">null</span>
                    ) : (
                      String(v)
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

