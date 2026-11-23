/**
 * DatasetExploreModal — fast, interactive EDA modal.
 *
 * Opens when the user clicks a dataset row body in DataSourcesSection.
 * One API call (GET /data-sources/{id}/profile?sample_rows=50) drives
 * the whole experience.
 *
 * Layout (viewport-bounded — left + right both scroll internally):
 *
 *   ┌──────────────────────────────────────────────────────────────┐
 *   │ Health pills (rows · cols · memory · dups · missing · types) │
 *   │ Heuristic chips (click → jump to column)                     │
 *   ├──────────────────────────┬───────────────────────────────────┤
 *   │ Sample (50)              │ [Columns] [Overview] [Correlations]│
 *   │  scroll x+y internally   │                                   │
 *   │  click header → select   │ Columns tab:                      │
 *   │  selected col highlights │   filter input                    │
 *   │                          │   column list (scrollable)        │
 *   │                          │     - dtype badge                 │
 *   │                          │     - "looks-like" tags           │
 *   │                          │     - sparkline (numeric)         │
 *   │                          │     - missing-% bar               │
 *   │                          │   selected column detail (scroll) │
 *   │                          │     - stats grid                  │
 *   │                          │     - histogram OR top-values     │
 *   │                          │     - top-5 correlated (numeric)  │
 *   │                          │                                   │
 *   │                          │ Overview tab:                     │
 *   │                          │   - dtype distribution bar        │
 *   │                          │   - top-N missing columns         │
 *   │                          │   - all warnings (full messages)  │
 *   │                          │                                   │
 *   │                          │ Correlations tab:                 │
 *   │                          │   - top-K strongest pairs         │
 *   │                          │   - mini heatmap (SVG)            │
 *   └──────────────────────────┴───────────────────────────────────┘
 *
 * Bonus ideas baked in:
 *   - "Target candidate" badge for low-cardinality numeric/boolean.
 *   - "ID-like" / "constant" / "high-cardinality" badges.
 *   - Click a correlated-column row → jumps the picker to that column.
 *   - Mini sparkline inline in the picker for numeric cols.
 *   - Column search box for navigating wide tables.
 */

import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Check, X } from 'lucide-react';
import { useParams } from 'react-router-dom';
import { CreateExperimentCta } from './CreateExperimentCta';
import type { TFunction } from 'i18next';
import { Dialog } from './Dialog';
import { errorMessage } from '@/api/client';
import { dataSourcesApi, type DatasetColumn, type DatasetProfile } from '@/api/endpoints';
import {
  EMPTY_VALUE,
  formatBytes,
  formatFixed,
  formatInteger,
  formatNumber,
  formatPercent,
} from '@/i18n/format';
import { kindLabelKey, kindShortKey, warningKindLabel, warningText } from './dataQuality.helpers';

export interface DatasetExploreModalProps {
  dataSourceId: string;
  dataSourceName: string;
  open: boolean;
  onClose: () => void;
}

const KIND_PALETTE: Record<string, string> = {
  numeric: 'bg-sky-500/15 text-sky-700 dark:text-sky-300',
  categorical: 'bg-violet-500/15 text-violet-700 dark:text-violet-300',
  datetime: 'bg-amber-500/15 text-amber-700 dark:text-amber-300',
  boolean: 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300',
  text: 'bg-ink-500/15 text-ink-700 dark:text-ink-300',
};

function fmtNum(n: number | string | null | undefined): string {
  if (n == null) return EMPTY_VALUE;
  if (typeof n === 'string') return n;
  if (!Number.isFinite(n)) return EMPTY_VALUE;
  if (Math.abs(n) >= 1000) return formatNumber(n, { maximumFractionDigits: 2 });
  if (Math.abs(n) >= 1) return formatNumber(n, { maximumFractionDigits: 4 });
  return formatNumber(n, { maximumSignificantDigits: 4 });
}

/** A 0-1 fraction as a percentage with one fixed decimal ("60.0%"). */
function pct1(fraction: number): string {
  return formatNumber(fraction, { style: 'percent', minimumFractionDigits: 1, maximumFractionDigits: 1 });
}

/** Label for a `type_counts` key, which the API types as a plain string. */
function kindName(kind: string, t: TFunction<'data'>): string {
  const key = kindLabelKey(kind);
  return key ? t(key) : kind;
}

function kindShort(kind: string, t: TFunction<'data'>): string {
  const key = kindShortKey(kind);
  return key ? t(key) : kind.slice(0, 3);
}

// Heuristic role hints — informational, not authoritative. The engine
// doesn't consume these yet; they're surfaced to help the user pick a
// target / drop ID columns / catch leakage before they configure a run.
function roleHints(
  c: DatasetColumn,
  rowCount: number,
  t: TFunction<'data'>,
): Array<{ label: string; tone: string; title: string }> {
  const out: Array<{ label: string; tone: string; title: string }> = [];
  if (c.is_constant) {
    out.push({ label: t('explore.hints.drop'), tone: 'amber', title: t('explore.hints.dropTitle') });
  }
  if (c.is_id_like) {
    out.push({ label: t('explore.hints.id'), tone: 'amber', title: t('explore.hints.idTitle') });
  }
  if (c.kind === 'boolean' || (c.kind === 'numeric' && c.unique > 0 && c.unique <= 10)) {
    out.push({ label: t('explore.hints.target'), tone: 'sky', title: t('explore.hints.targetTitle') });
  }
  if (c.kind === 'categorical' && c.unique > 50 && c.cardinality_pct > 0.8) {
    out.push({ label: t('explore.hints.leak'), tone: 'rose', title: t('explore.hints.leakTitle') });
  }
  if (c.missing_pct > 0.5) {
    out.push({
      label: t('explore.hints.sparse'),
      tone: 'amber',
      title: t('explore.hints.sparseTitle', { pct: formatPercent(c.missing_pct, 0) }),
    });
  }
  // unused param — keep signature stable for future heuristics
  void rowCount;
  return out;
}

const HINT_TONE: Record<string, string> = {
  amber: 'bg-amber-500/15 text-amber-700 dark:text-amber-300',
  sky: 'bg-sky-500/15 text-sky-700 dark:text-sky-300',
  rose: 'bg-rose-500/15 text-rose-700 dark:text-rose-300',
};

export function DatasetExploreModal({
  dataSourceId,
  dataSourceName,
  open,
  onClose,
}: DatasetExploreModalProps) {
  const { t } = useTranslation('data');
  const profile = useQuery({
    queryKey: ['data-source', dataSourceId, 'profile-explore'],
    queryFn: () => dataSourcesApi.profile(dataSourceId, 50),
    enabled: open && !!dataSourceId,
    staleTime: 30_000,
  });

  return (
    <Dialog
      open={open}
      onClose={onClose}
      size="full"
      noBodyPadding
      title={dataSourceName}
      description={t('explore.description')}
    >
      <div className="flex-1 min-h-0 flex flex-col">
        {profile.isLoading && (
          <div className="flex-1 grid place-items-center text-sm text-ink-500">
            {t('explore.loading')}
          </div>
        )}
        {profile.error && (
          <div className="flex-1 grid place-items-center text-sm text-danger-600">
            {t('explore.loadError', { error: errorMessage(profile.error) })}
          </div>
        )}
        {profile.data && <ExploreBody profile={profile.data} dataSourceId={dataSourceId} />}
      </div>
    </Dialog>
  );
}

// ─── Body ────────────────────────────────────────────────────────────

type RightTab = 'columns' | 'overview' | 'correlations';

function ExploreBody({ profile, dataSourceId }: { profile: DatasetProfile; dataSourceId: string }) {
  const { t } = useTranslation('data');
  const { wsId = '' } = useParams<{ wsId: string }>();
  const [selectedCol, setSelectedCol] = useState<string | null>(
    profile.columns[0]?.name ?? null,
  );
  const [tab, setTab] = useState<RightTab>('columns');

  const selected = profile.columns.find((c) => c.name === selectedCol) ?? null;

  return (
    <div className="flex-1 min-h-0 flex flex-col">
      {/* Top header row — health + warnings */}
      <div className="px-6 pt-3 pb-3 space-y-2 shrink-0 border-b border-ink-100 dark:border-ink-800">
        <HealthStrip profile={profile} />
        <WarningsStrip
          warnings={profile.warnings}
          onJump={(c) => {
            setTab('columns');
            setSelectedCol(c);
          }}
        />
        {wsId && <CreateExperimentCta wsId={wsId} dataSourceId={dataSourceId} />}
      </div>

      {/* Body — flex split (not grid; grid rows default to content-height
          which lets children grow past the parent). 7/5 width split with
          each pane being its own flex column that scrolls internally. */}
      <div className="flex-1 min-h-0 flex flex-col overflow-y-auto md:flex-row md:overflow-visible">
        {/* Left — sample rows (stacked above the detail pane under md) */}
        <section className="flex flex-col min-w-0 min-h-[16rem] md:min-h-0 border-b md:border-b-0 md:border-r border-ink-100 dark:border-ink-800 md:[flex:7_1_0%]">
          <div className="px-4 pt-2 pb-1 shrink-0 flex items-baseline justify-between">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-ink-500">
              {t('explore.sampleTitle', { n: formatInteger(profile.sample.length) })}
            </h3>
            {selected && (
              <span className="text-[11px] text-ink-500">
                {t('explore.sampleHint')}
              </span>
            )}
          </div>
          <div className="flex-1 overflow-auto px-4 pb-4" data-i18n-ignore>
            <table className="text-xs min-w-full">
              <thead className="bg-ink-50 dark:bg-ink-950/40 sticky top-0 z-10">
                <tr>
                  {profile.columns.map((c) => (
                    <th
                      key={c.name}
                      tabIndex={0}
                      onClick={() => {
                        setTab('columns');
                        setSelectedCol(c.name);
                      }}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault();
                          setTab('columns');
                          setSelectedCol(c.name);
                        }
                      }}
                      className={`px-2 py-1.5 text-left font-medium border-b border-ink-200 dark:border-ink-800 cursor-pointer hover:bg-ink-100 dark:hover:bg-ink-800 whitespace-nowrap ${
                        selectedCol === c.name
                          ? 'bg-accent-500/10 dark:bg-accent-500/20 text-accent-700 dark:text-accent-300'
                          : 'text-ink-700 dark:text-ink-300'
                      }`}
                      title={`${c.dtype} · ${t(`kinds.${c.kind}`)}`}
                    >
                      {c.name}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {profile.sample.map((row, i) => (
                  <tr key={i} className="border-t border-ink-100 dark:border-ink-900">
                    {profile.columns.map((c) => {
                      const v = (row as Record<string, unknown>)[c.name];
                      const isSel = selectedCol === c.name;
                      return (
                        <td
                          key={c.name}
                          className={`px-2 py-1 truncate max-w-[180px] ${
                            isSel
                              ? 'bg-accent-500/5 dark:bg-accent-500/10 text-ink-900 dark:text-ink-50'
                              : 'text-ink-700 dark:text-ink-300'
                          }`}
                          title={v == null ? 'null' : String(v)}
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
        </section>

        {/* Right — tabbed pane */}
        <section className="flex flex-col min-w-0 min-h-[16rem] md:min-h-0 md:[flex:5_1_0%]">
          <div className="px-4 pt-2 shrink-0 flex items-center gap-1 border-b border-ink-100 dark:border-ink-800">
            <TabButton active={tab === 'columns'} onClick={() => setTab('columns')}>
              {t('explore.tabColumns')}
              <span className="ml-1 text-[10px] text-ink-500 dark:text-ink-400">({formatInteger(profile.columns.length)})</span>
            </TabButton>
            <TabButton active={tab === 'overview'} onClick={() => setTab('overview')}>
              {t('explore.tabOverview')}
              {profile.warnings.length > 0 && (
                <span className="ml-1 text-[10px] px-1 rounded bg-amber-500/15 text-amber-700 dark:text-amber-300">
                  {formatInteger(profile.warnings.length)}
                </span>
              )}
            </TabButton>
            <TabButton
              active={tab === 'correlations'}
              onClick={() => setTab('correlations')}
              disabled={!profile.correlations}
              title={!profile.correlations ? t('explore.noCorrelations') : undefined}
            >
              {t('explore.tabCorrelations')}
            </TabButton>
          </div>

          <div className="flex-1 min-h-0 flex flex-col">
            {tab === 'columns' && (
              <ColumnsTab
                profile={profile}
                selected={selected}
                onSelect={setSelectedCol}
              />
            )}
            {tab === 'overview' && <OverviewTab profile={profile} onJump={(c) => { setTab('columns'); setSelectedCol(c); }} />}
            {tab === 'correlations' && profile.correlations && (
              <CorrelationsTab
                corr={profile.correlations}
                onJump={(c) => { setTab('columns'); setSelectedCol(c); }}
              />
            )}
          </div>
        </section>
      </div>
    </div>
  );
}

// ─── Tab button primitive ──────────────────────────────────────────

function TabButton({
  active,
  onClick,
  disabled,
  title,
  children,
}: {
  active: boolean;
  onClick: () => void;
  disabled?: boolean;
  title?: string;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      title={title}
      aria-pressed={active}
      className={`px-3 py-2 text-xs font-medium transition-colors -mb-px border-b-2 ${
        disabled
          ? 'text-ink-300 dark:text-ink-700 cursor-not-allowed border-transparent'
          : active
            ? 'text-ink-900 dark:text-ink-50 border-accent-500'
            : 'text-ink-500 hover:text-ink-900 dark:hover:text-ink-50 border-transparent'
      }`}
    >
      {children}
    </button>
  );
}

// ─── Columns tab ────────────────────────────────────────────────────

function ColumnsTab({
  profile,
  selected,
  onSelect,
}: {
  profile: DatasetProfile;
  selected: DatasetColumn | null;
  onSelect: (name: string) => void;
}) {
  const { t } = useTranslation('data');
  const [search, setSearch] = useState('');
  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return profile.columns;
    return profile.columns.filter((c) => c.name.toLowerCase().includes(q));
  }, [profile.columns, search]);

  // Single scroll container for the whole tab: filter + (short, capped)
  // column picker + selected-column detail flow inline. The picker has a
  // small internal scroll only because at 19+ columns the full list would
  // dominate; the detail card always sits directly below it.
  return (
    <div className="flex-1 min-h-0 overflow-y-auto">
      <div className="px-4 pt-2 pb-3 space-y-3">
        <input
          type="text"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder={t('explore.filterPlaceholder')}
          aria-label={t('explore.filterPlaceholder')}
          className="input text-xs"
        />

        <div className="rounded-lg border border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 max-h-[180px] overflow-y-auto">
          <ul className="divide-y divide-ink-100 dark:divide-ink-900">
            {filtered.map((c) => (
              <li key={c.name}>
                <button
                  type="button"
                  onClick={() => onSelect(c.name)}
                  className={`w-full text-left px-3 py-1.5 flex items-center gap-2 hover:bg-ink-50 dark:hover:bg-ink-800 transition-colors ${
                    selected?.name === c.name
                      ? 'bg-accent-500/10 dark:bg-accent-500/20'
                      : ''
                  }`}
                >
                  <span
                    className={`text-[10px] uppercase font-semibold px-1.5 py-0.5 rounded shrink-0 ${
                      KIND_PALETTE[c.kind] ?? KIND_PALETTE.text
                    }`}
                  >
                    {kindShort(c.kind, t)}
                  </span>
                  <span
                    className="text-xs font-medium text-ink-900 dark:text-ink-50 truncate flex-1"
                    data-i18n-ignore
                  >
                    {c.name}
                  </span>
                  {c.kind === 'numeric' && c.histogram.length > 0 && (
                    <Sparkline bins={c.histogram} />
                  )}
                  <MissingBar pct={c.missing_pct} />
                </button>
              </li>
            ))}
            {filtered.length === 0 && (
              <li className="px-3 py-4 text-center text-xs text-ink-500">
                {t('explore.noMatch', { search })}
              </li>
            )}
          </ul>
        </div>

        {selected ? (
          <ColumnDetail column={selected} profile={profile} onJump={onSelect} />
        ) : (
          <div className="text-xs text-ink-500 text-center py-6">
            {t('explore.selectColumn')}
          </div>
        )}
      </div>
    </div>
  );
}

// ─── Overview tab ───────────────────────────────────────────────────

function OverviewTab({
  profile,
  onJump,
}: {
  profile: DatasetProfile;
  onJump: (col: string) => void;
}) {
  const { t } = useTranslation('data');
  const missingRanked = useMemo(
    () =>
      [...profile.columns]
        .filter((c) => c.missing > 0)
        .sort((a, b) => b.missing_pct - a.missing_pct)
        .slice(0, 8),
    [profile.columns],
  );

  const totalCols = profile.columns.length;
  const typeBars = Object.entries(profile.type_counts).map(([k, v]) => ({
    kind: k,
    count: v,
    pct: totalCols > 0 ? (v / totalCols) * 100 : 0,
  }));

  return (
    <div className="flex-1 min-h-0 overflow-y-auto px-4 py-3 space-y-4">
      <section>
        <h4 className="text-[10px] uppercase tracking-wider text-ink-500 mb-2">
          {t('explore.typeDistribution')}
        </h4>
        <div className="rounded-lg border border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 p-3 space-y-1.5">
          {typeBars.map((bar) => (
            <div key={bar.kind} className="text-xs">
              <div className="flex items-center justify-between mb-0.5">
                <span
                  className={`text-[10px] uppercase font-semibold px-1.5 py-0.5 rounded ${
                    KIND_PALETTE[bar.kind] ?? KIND_PALETTE.text
                  }`}
                >
                  {kindName(bar.kind, t)}
                </span>
                <span className="text-ink-500 tabular-nums">
                  {formatInteger(bar.count)} · {formatPercent(bar.pct / 100, 0)}
                </span>
              </div>
              <div className="h-1.5 rounded bg-ink-100 dark:bg-ink-800 overflow-hidden">
                <div
                  className="h-full bg-accent-500/70"
                  style={{ width: `${bar.pct}%` }}
                />
              </div>
            </div>
          ))}
        </div>
      </section>

      <section>
        <h4 className="text-[10px] uppercase tracking-wider text-ink-500 mb-2">
          {missingRanked.length
            ? t('explore.missingTop', { n: formatInteger(missingRanked.length) })
            : t('explore.missingTopNone')}
        </h4>
        {missingRanked.length === 0 ? (
          <div className="rounded-lg border border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 p-3 text-xs text-ink-500">
            <Check className="mr-1 inline h-3.5 w-3.5" aria-hidden />
            {t('explore.noMissing')}
          </div>
        ) : (
          <div className="rounded-lg border border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 divide-y divide-ink-100 dark:divide-ink-900">
            {missingRanked.map((c) => (
              <button
                key={c.name}
                type="button"
                onClick={() => onJump(c.name)}
                className="w-full text-left px-3 py-1.5 hover:bg-ink-50 dark:hover:bg-ink-800 text-xs"
              >
                <div className="flex items-center justify-between mb-0.5">
                  <span className="font-medium text-ink-900 dark:text-ink-50 truncate" data-i18n-ignore>
                    {c.name}
                  </span>
                  <span className="text-ink-500 tabular-nums">
                    {formatInteger(c.missing)} ({pct1(c.missing_pct)})
                  </span>
                </div>
                <MissingBar pct={c.missing_pct} wide />
              </button>
            ))}
          </div>
        )}
      </section>

      <section>
        <h4 className="text-[10px] uppercase tracking-wider text-ink-500 mb-2">
          {t('explore.warningsTitle', { n: formatInteger(profile.warnings.length) })}
        </h4>
        {profile.warnings.length === 0 ? (
          <div className="rounded-lg border border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 p-3 text-xs text-ink-500">
            <Check className="mr-1 inline h-3.5 w-3.5" aria-hidden />
            {t('explore.noWarnings')}
          </div>
        ) : (
          <ul className="space-y-1.5">
            {profile.warnings.map((w, i) => {
              const tone =
                w.severity === 'error'
                  ? 'border-danger-300 bg-danger-50 dark:bg-danger-950/30 text-danger-700 dark:text-danger-300'
                  : w.severity === 'warn'
                    ? 'border-amber-300 bg-amber-50 dark:bg-amber-950/30 text-amber-800 dark:text-amber-200'
                    : 'border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 text-ink-700 dark:text-ink-300';
              return (
                <li key={i}>
                  {w.column ? (
                    <button
                      type="button"
                      onClick={() => w.column && onJump(w.column)}
                      className={`block w-full text-left text-xs rounded-md border px-3 py-2 ${tone} hover:opacity-90`}
                    >
                    <div className="flex items-center justify-between mb-0.5">
                      <span className="font-semibold uppercase tracking-wider text-[10px]">
                        {warningKindLabel(w.kind, t)}
                      </span>
                      {w.column && (
                        <code className="text-[10px] font-mono opacity-80" data-i18n-ignore>
                          {w.column}
                        </code>
                      )}
                    </div>
                    <p>{warningText(w, t)}</p>
                    </button>
                  ) : (
                    <div className={`text-xs rounded-md border px-3 py-2 ${tone}`}>
                    <div className="flex items-center justify-between mb-0.5">
                      <span className="font-semibold uppercase tracking-wider text-[10px]">
                        {warningKindLabel(w.kind, t)}
                      </span>
                      {w.column && (
                        <code className="text-[10px] font-mono opacity-80" data-i18n-ignore>
                          {w.column}
                        </code>
                      )}
                    </div>
                    <p>{warningText(w, t)}</p>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </div>
  );
}

// ─── Correlations tab ──────────────────────────────────────────────

function CorrelationsTab({
  corr,
  onJump,
}: {
  corr: NonNullable<DatasetProfile['correlations']>;
  onJump: (col: string) => void;
}) {
  const { t } = useTranslation('data');
  const pairs = useMemo(() => {
    const out: Array<{ a: string; b: string; r: number }> = [];
    for (let i = 0; i < corr.columns.length; i++) {
      for (let j = i + 1; j < corr.columns.length; j++) {
        const r = corr.matrix[i][j];
        if (Number.isFinite(r)) {
          out.push({ a: corr.columns[i], b: corr.columns[j], r });
        }
      }
    }
    out.sort((x, y) => Math.abs(y.r) - Math.abs(x.r));
    return out.slice(0, 10);
  }, [corr]);

  // Mini heatmap config
  const N = corr.columns.length;
  const cellSize = Math.max(8, Math.min(20, Math.floor(280 / Math.max(N, 1))));
  const heatmapSize = cellSize * N;

  return (
    <div className="flex-1 min-h-0 overflow-y-auto px-4 py-3 space-y-4">
      <section>
        <h4 className="text-[10px] uppercase tracking-wider text-ink-500 mb-2">
          {t('explore.topCorrelations', { n: formatInteger(pairs.length) })}
        </h4>
        <ul className="space-y-1.5" data-i18n-ignore>
          {pairs.map((p, i) => {
            const mag = Math.abs(p.r);
            const tone =
              mag > 0.7
                ? 'bg-emerald-500/80'
                : mag > 0.4
                  ? 'bg-emerald-500/50'
                  : 'bg-ink-400/60';
            return (
              <li key={i} className="text-xs">
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => onJump(p.a)}
                    className="font-medium text-ink-900 dark:text-ink-50 truncate hover:underline max-w-[35%] text-left"
                  >
                    {p.a}
                  </button>
                  <X size={12} className="shrink-0 text-ink-500 dark:text-ink-400" aria-hidden />
                  <button
                    type="button"
                    onClick={() => onJump(p.b)}
                    className="font-medium text-ink-900 dark:text-ink-50 truncate hover:underline max-w-[35%] text-left"
                  >
                    {p.b}
                  </button>
                  <span className="ml-auto tabular-nums text-ink-500 w-12 text-right">
                    {p.r >= 0 ? '+' : ''}
                    {formatFixed(p.r, 2)}
                  </span>
                </div>
                <div className="mt-0.5 h-1.5 rounded bg-ink-100 dark:bg-ink-800 overflow-hidden">
                  <div
                    className={`h-full ${tone}`}
                    style={{
                      width: `${mag * 100}%`,
                      marginLeft: p.r < 0 ? `${(1 - mag) * 100}%` : 0,
                    }}
                  />
                </div>
              </li>
            );
          })}
        </ul>
      </section>

      <section>
        <h4 className="text-[10px] uppercase tracking-wider text-ink-500 mb-2">
          {t('explore.heatmap', { n: formatInteger(N) })}
        </h4>
        <div
          className="rounded-lg border border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 p-2 inline-block max-w-full overflow-auto"
          data-i18n-ignore
        >
          <svg
            width={heatmapSize}
            height={heatmapSize}
            className="block"
            role="img"
            aria-label={t('explore.heatmapAria', { n: formatInteger(N) })}
          >
            {corr.matrix.map((row, i) =>
              row.map((v, j) => (
                <rect
                  key={`${i}-${j}`}
                  x={j * cellSize}
                  y={i * cellSize}
                  width={cellSize}
                  height={cellSize}
                  fill={correlationColor(v)}
                >
                  <title>
                    {corr.columns[i]} × {corr.columns[j]} = {formatFixed(v, 3)}
                  </title>
                </rect>
              )),
            )}
          </svg>
        </div>
        <div className="mt-2 flex items-center gap-2 text-[10px] text-ink-500">
          <span className="inline-block w-4 h-2 rounded" style={{ background: correlationColor(-1) }} /> -1
          <span className="inline-block w-4 h-2 rounded" style={{ background: correlationColor(0) }} /> 0
          <span className="inline-block w-4 h-2 rounded" style={{ background: correlationColor(1) }} /> +1
        </div>
      </section>
    </div>
  );
}

function correlationColor(r: number): string {
  // Diverging: red (neg) → white (0) → blue (pos). Magnitude → saturation.
  const mag = Math.min(1, Math.abs(r));
  const a = mag * 0.85;
  if (r >= 0) {
    return `rgba(14, 165, 233, ${a})`; // sky-500
  } else {
    return `rgba(244, 63, 94, ${a})`; // rose-500
  }
}

// ─── Health strip (top) ─────────────────────────────────────────────

function HealthStrip({ profile }: { profile: DatasetProfile }) {
  const { t } = useTranslation('data');
  const tiles: Array<{ label: string; value: string; tone?: string }> = [
    { label: t('explore.health.rows'), value: formatInteger(profile.shape.rows) },
    { label: t('explore.health.columns'), value: formatInteger(profile.shape.cols) },
    { label: t('explore.health.memory'), value: formatBytes(profile.memory_bytes) },
    {
      label: t('explore.health.duplicates'),
      value: formatInteger(profile.duplicates),
      tone: profile.duplicates > 0 ? 'amber' : undefined,
    },
    {
      label: t('explore.health.missing'),
      value: pct1(profile.missing_pct),
      tone:
        profile.missing_pct > 0.5
          ? 'red'
          : profile.missing_pct > 0.2
            ? 'amber'
            : undefined,
    },
  ];

  return (
    <div className="flex flex-wrap items-stretch gap-2">
      {tiles.map((tile) => (
        <div
          key={tile.label}
          className={`rounded-md border px-3 py-1 ${
            tile.tone === 'amber'
              ? 'border-amber-300 bg-amber-50 dark:bg-amber-950/30'
              : tile.tone === 'red'
                ? 'border-danger-300 bg-danger-50 dark:bg-danger-950/30'
                : 'border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900'
          }`}
        >
          <p className="text-[10px] uppercase tracking-wider text-ink-500 leading-tight">
            {tile.label}
          </p>
          <p className="text-sm font-semibold text-ink-900 dark:text-ink-50 leading-tight">
            {tile.value}
          </p>
        </div>
      ))}
      <div className="rounded-md border border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 px-3 py-1 flex items-center gap-2">
        <p className="text-[10px] uppercase tracking-wider text-ink-500">{t('explore.health.types')}</p>
        <div className="flex items-center gap-1">
          {Object.entries(profile.type_counts).map(([k, v]) => (
            <span
              key={k}
              className={`text-[10px] uppercase font-semibold px-1.5 py-0.5 rounded ${
                KIND_PALETTE[k] ?? KIND_PALETTE.text
              }`}
              title={t('explore.health.typeCountTitle', {
                count: v,
                n: formatInteger(v),
                kind: kindName(k, t),
              })}
            >
              {kindShort(k, t)}·{formatInteger(v)}
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}

// ─── Warnings chip strip (top) ─────────────────────────────────────

function WarningsStrip({
  warnings,
  onJump,
}: {
  warnings: DatasetProfile['warnings'];
  onJump: (col: string) => void;
}) {
  const { t } = useTranslation('data');
  if (warnings.length === 0) return null;
  return (
    <div className="flex max-h-20 flex-wrap items-center gap-1.5 overflow-y-auto">
      <span className="text-[10px] uppercase tracking-wider text-ink-500 mr-1">
        {t('explore.heuristics')}
      </span>
      {warnings.map((w, i) => {
        const tone =
          w.severity === 'error'
            ? 'bg-danger-500/15 text-danger-700 dark:text-danger-300'
            : w.severity === 'warn'
              ? 'bg-amber-500/15 text-amber-700 dark:text-amber-300'
              : 'bg-ink-500/10 text-ink-700 dark:text-ink-300';
        return (
          <button
            key={i}
            type="button"
            onClick={() => w.column && onJump(w.column)}
            className={`text-[11px] px-2 py-0.5 rounded ${tone} ${
              w.column ? 'hover:opacity-80 cursor-pointer' : 'cursor-default'
            }`}
            title={warningText(w, t)}
          >
            {w.column
              ? t('explore.warningChip', { column: w.column, kind: warningKindLabel(w.kind, t) })
              : warningKindLabel(w.kind, t)}
          </button>
        );
      })}
    </div>
  );
}

// ─── Per-column detail ─────────────────────────────────────────────

function ColumnDetail({
  column,
  profile,
  onJump,
}: {
  column: DatasetColumn;
  profile: DatasetProfile;
  onJump: (col: string) => void;
}) {
  const { t } = useTranslation('data');
  const stats = column.stats ?? {};
  const hints = roleHints(column, profile.shape.rows, t);

  const statRows: Array<[string, number | string | null | undefined]> = [
    [t('explore.stats.unique'), column.unique],
    [t('explore.stats.cardinality'), pct1(column.cardinality_pct)],
    [t('explore.stats.missing'), `${formatInteger(column.missing)} (${pct1(column.missing_pct)})`],
    [t('explore.stats.dtype'), column.dtype],
  ];
  if (column.kind === 'numeric') {
    statRows.push(
      [t('explore.stats.min'), stats.min ?? null],
      [t('explore.stats.max'), stats.max ?? null],
      [t('explore.stats.mean'), stats.mean ?? null],
      [t('explore.stats.median'), stats.median ?? null],
      [t('explore.stats.std'), stats.std ?? null],
      [t('explore.stats.q1'), stats.q1 ?? null],
      [t('explore.stats.q3'), stats.q3 ?? null],
      [t('explore.stats.skew'), stats.skew ?? null],
      [t('explore.stats.kurtosis'), stats.kurtosis ?? null],
      [t('explore.stats.zerosPct'), stats.zeros_pct ?? null],
      [t('explore.stats.outliers'), stats.outliers_iqr ?? null],
    );
  }

  return (
    <div className="rounded-lg border border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 p-3 space-y-3">
      <div className="flex items-center gap-2 flex-wrap">
        <span
          className={`text-[10px] uppercase font-semibold px-1.5 py-0.5 rounded ${
            KIND_PALETTE[column.kind] ?? KIND_PALETTE.text
          }`}
        >
          {t(`kinds.${column.kind}`)}
        </span>
        <h4
          className="text-sm font-semibold text-ink-900 dark:text-ink-50 truncate flex-1 min-w-0"
          data-i18n-ignore
        >
          {column.name}
        </h4>
        {hints.map((h, i) => (
          <span
            key={i}
            className={`text-[10px] px-1.5 py-0.5 rounded ${HINT_TONE[h.tone]}`}
            title={h.title}
          >
            {h.label}
          </span>
        ))}
      </div>

      {/* Stats grid */}
      <div className="grid grid-cols-2 gap-x-3 gap-y-1 text-xs">
        {statRows.map(([k, v]) => (
          <div
            key={k}
            className="flex items-center justify-between border-b border-ink-100 dark:border-ink-900 py-0.5"
          >
            <span className="text-ink-500">{k}</span>
            <span
              className="font-medium text-ink-900 dark:text-ink-50 truncate ml-2 tabular-nums"
              data-i18n-ignore
            >
              {fmtNum(v as number | string | null | undefined)}
            </span>
          </div>
        ))}
      </div>

      {/* Histogram (numeric) */}
      {column.kind === 'numeric' && column.histogram.length > 0 && (
        <div>
          <p className="text-[10px] uppercase tracking-wider text-ink-500 mb-1">
            {t('explore.distribution')}
          </p>
          <Histogram bins={column.histogram} />
        </div>
      )}

      {/* Top values (non-numeric) */}
      {column.kind !== 'numeric' && column.top_values.length > 0 && (
        <div>
          <p className="text-[10px] uppercase tracking-wider text-ink-500 mb-1">
            {t('explore.topValues', { n: formatInteger(column.top_values.length) })}
          </p>
          <TopValues rows={column.top_values} />
        </div>
      )}

      {/* Most correlated (numeric only, with matrix) */}
      {column.kind === 'numeric' && profile.correlations && (
        <CorrelatedColumns
          column={column.name}
          corr={profile.correlations}
          onJump={onJump}
        />
      )}
    </div>
  );
}

// ─── Histogram (used in detail) ────────────────────────────────────

function Histogram({ bins }: { bins: DatasetColumn['histogram'] }) {
  const max = Math.max(...bins.map((b) => b.count), 1);
  return (
    <div className="flex items-end gap-0.5 h-16 px-1 rounded bg-ink-50 dark:bg-ink-950/40 pt-1">
      {bins.map((b, i) => {
        const h = Math.max(2, Math.round((b.count / max) * 100));
        return (
          <div
            key={i}
            className="flex-1 bg-accent-500/70 hover:bg-accent-500 rounded-t transition-colors"
            style={{ height: `${h}%` }}
            title={`[${fmtNum(b.bin_start)}, ${fmtNum(b.bin_end)}) — ${b.count}`}
          />
        );
      })}
    </div>
  );
}

// ─── Inline sparkline (column picker) ──────────────────────────────

function Sparkline({ bins }: { bins: DatasetColumn['histogram'] }) {
  const max = Math.max(...bins.map((b) => b.count), 1);
  return (
    <div className="flex items-end gap-px h-3 w-14 shrink-0">
      {bins.slice(0, 14).map((b, i) => {
        const h = Math.max(1, Math.round((b.count / max) * 100));
        return (
          <div
            key={i}
            className="flex-1 bg-sky-400/70 dark:bg-sky-500/60 rounded-sm"
            style={{ height: `${h}%` }}
          />
        );
      })}
    </div>
  );
}

// ─── Top values bar list ───────────────────────────────────────────

function TopValues({ rows }: { rows: DatasetColumn['top_values'] }) {
  const { t } = useTranslation('data');
  const max = Math.max(...rows.map((r) => r.pct), 1);
  return (
    <ul className="space-y-1">
      {rows.map((r) => (
        <li key={r.value} className="text-xs">
          <div className="flex items-center justify-between mb-0.5">
            <span
              className="font-medium text-ink-900 dark:text-ink-50 truncate max-w-[60%]"
              title={r.value}
            >
              {r.value ? (
                <span data-i18n-ignore>{r.value}</span>
              ) : (
                <em className="text-ink-500 dark:text-ink-400">{t('explore.emptyValue')}</em>
              )}
            </span>
            <span className="text-ink-500 tabular-nums">
              {formatInteger(r.count)} · {pct1(r.pct / 100)}
            </span>
          </div>
          <div className="h-1.5 rounded bg-ink-100 dark:bg-ink-800 overflow-hidden">
            <div
              className="h-full bg-violet-500/80"
              style={{ width: `${(r.pct / max) * 100}%` }}
            />
          </div>
        </li>
      ))}
    </ul>
  );
}

// ─── Correlated columns (per-column detail) ────────────────────────

function CorrelatedColumns({
  column,
  corr,
  onJump,
}: {
  column: string;
  corr: NonNullable<DatasetProfile['correlations']>;
  onJump: (col: string) => void;
}) {
  const { t } = useTranslation('data');
  const idx = corr.columns.indexOf(column);
  if (idx < 0) return null;
  const row = corr.matrix[idx];
  const ranked = corr.columns
    .map((name, i) => ({ name, r: row[i] }))
    .filter((x) => x.name !== column && Number.isFinite(x.r))
    .sort((a, b) => Math.abs(b.r) - Math.abs(a.r))
    .slice(0, 5);

  if (ranked.length === 0) return null;

  return (
    <div>
      <p className="text-[10px] uppercase tracking-wider text-ink-500 mb-1">
        {t('explore.topCorrelated')}
      </p>
      <ul className="space-y-1" data-i18n-ignore>
        {ranked.map((x) => {
          const mag = Math.abs(x.r);
          const tone =
            mag > 0.7
              ? 'bg-emerald-500/80'
              : mag > 0.4
                ? 'bg-emerald-500/50'
                : 'bg-ink-400/60';
          const sign = x.r >= 0 ? '+' : '';
          return (
            <li key={x.name} className="text-xs">
              <button
                type="button"
                onClick={() => onJump(x.name)}
                className="w-full flex items-center gap-2 hover:bg-ink-50 dark:hover:bg-ink-800 rounded px-1 py-0.5"
              >
                <span className="truncate font-medium text-ink-800 dark:text-ink-200 max-w-[55%] text-left">
                  {x.name}
                </span>
                <div className="flex-1 h-1.5 rounded bg-ink-100 dark:bg-ink-800 overflow-hidden">
                  <div
                    className={`h-full ${tone}`}
                    style={{
                      width: `${mag * 100}%`,
                      marginLeft: x.r < 0 ? `${(1 - mag) * 100}%` : 0,
                    }}
                  />
                </div>
                <span className="tabular-nums text-ink-500 w-12 text-right">
                  {sign}
                  {formatFixed(x.r, 2)}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

// ─── Missing-% bar (column picker + overview) ──────────────────────

function MissingBar({ pct, wide }: { pct: number; wide?: boolean }) {
  // ``pct`` is a 0-1 fraction (the API's convention); display is 0-100.
  const display = Math.max(0, Math.min(100, pct * 100));
  if (display === 0) {
    return (
      <span className={`text-[10px] text-ink-500 dark:text-ink-400 ${wide ? 'w-12' : 'w-10'} text-right shrink-0`}>
        {formatPercent(0, 0)}
      </span>
    );
  }
  const tone =
    display > 50 ? 'bg-danger-500' : display > 20 ? 'bg-amber-500' : 'bg-ink-400';
  return (
    <div className={`flex items-center gap-1 ${wide ? 'w-full' : 'w-12'} shrink-0`}>
      <div className="flex-1 h-1 rounded bg-ink-100 dark:bg-ink-800 overflow-hidden">
        <div className={`h-full ${tone}`} style={{ width: `${display}%` }} />
      </div>
      {!wide && (
        <span className="text-[9px] text-ink-500 tabular-nums w-6 text-right">
          {formatPercent(display / 100, 0)}
        </span>
      )}
    </div>
  );
}
