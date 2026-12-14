/**
 * Deployments > Fleet: every endpoint of the workspace on one screen (health, SLO, error budget,
 * drift, alerts, cost, owner), sortable and filterable, with batch actions on the selection.
 */
import { Fragment, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { ArrowDown, ArrowUp, ChevronDown, ChevronRight, Pause, Play, Rewind, Scaling, Search } from 'lucide-react';
import { fleetApi, type FleetActionKind, type FleetRow } from '@/api/fleet';
import { StatusChip } from '@/components/deploy/StatusChip';
import { Button } from '@/components/ui/Button';
import { Checkbox } from '@/components/ui/Checkbox';
import { HelpTip } from '@/components/ui/HelpTip';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { Select } from '@/components/ui/Select';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { ActionsPanel } from './ActionsPanel';
import { BatchActionDialog } from './BatchActionDialog';
import { FleetRowDetail } from './FleetRowDetail';
import { RunbooksPanel } from './RunbooksPanel';
import { HEALTHS, TH, budgetBar, budgetTone, driftTone, fmtMoney, fmtMs, healthTone } from './fleetUi';

type SortKey = 'health' | 'slug' | 'p95' | 'budget' | 'drift' | 'cost' | 'requests' | 'owner';

const COLUMNS: { key: SortKey; label: string; help?: 'deploy.fleetHealth' | 'deploy.errorBudget' | 'deploy.fleetDrift' | 'deploy.fleetCost' }[] = [
  { key: 'slug', label: 'endpoint' },
  { key: 'health', label: 'health', help: 'deploy.fleetHealth' },
  { key: 'p95', label: 'p95' },
  { key: 'budget', label: 'budget', help: 'deploy.errorBudget' },
  { key: 'drift', label: 'drift', help: 'deploy.fleetDrift' },
  { key: 'requests', label: 'requests' },
  { key: 'cost', label: 'cost', help: 'deploy.fleetCost' },
  { key: 'owner', label: 'owner' },
];

export function FleetTab({ wsId }: { wsId: string }) {
  const { t } = useTranslation('deploy');
  const { canWrite } = useWorkspaceAccess(wsId);
  const [q, setQ] = useState('');
  const [health, setHealth] = useState('');
  const [mode, setMode] = useState('');
  const [alerting, setAlerting] = useState(false);
  const [sort, setSort] = useState<SortKey>('health');
  const [order, setOrder] = useState<'asc' | 'desc'>('asc');
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [open, setOpen] = useState<string | null>(null);
  const [batch, setBatch] = useState<FleetActionKind | null>(null);

  const params = useMemo(
    () => ({
      q: q.trim() || undefined,
      health: health || undefined,
      mode: mode || undefined,
      alerting: alerting || undefined,
      sort,
      order,
      limit: 200,
    }),
    [q, health, mode, alerting, sort, order],
  );
  const fleet = useQuery({
    queryKey: ['fleet', wsId, params],
    queryFn: () => fleetApi.list(wsId, params),
    enabled: !!wsId,
    refetchInterval: (query) => (query.state.status === 'error' ? false : 15_000),
  });
  const data = fleet.data;
  const rows = data?.items ?? [];
  const chosen = rows.filter((r) => selected.has(r.id));
  const allChecked = rows.length > 0 && chosen.length === rows.length;

  const toggle = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const sortBy = (key: SortKey) => {
    if (key === sort) setOrder(order === 'asc' ? 'desc' : 'asc');
    else {
      setSort(key);
      setOrder(key === 'cost' || key === 'requests' || key === 'p95' ? 'desc' : 'asc');
    }
  };

  return (
    <div className="space-y-6" data-testid="fleet-tab">
      <p className="hint max-w-3xl">{t('fleet.intro')}</p>

      {data && (
        <dl className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6" aria-label={t('fleet.summary.label')}>
          {(
            [
              ['endpoints', formatInteger(data.summary.endpoints)],
              ['requests', formatInteger(data.summary.requests_30d)],
              ['errors', formatInteger(data.summary.errors_30d)],
              ['alerts', formatInteger(data.summary.open_alerts)],
              ['breaches', formatInteger(data.summary.slo_breaches)],
              ['cost', fmtMoney(data.summary.cost_30d, rows[0]?.cost.currency ?? 'USD', data.summary.cost_30d > 0)],
            ] as const
          ).map(([k, v]) => (
            <div key={k} className="rounded-lg border border-[#ececef] px-2.5 py-2 dark:border-ink-800">
              <dt className="text-[11.5px] text-ink-500">{t(`fleet.summary.${k}`)}</dt>
              <dd className="mt-0.5 font-mono text-[15px] tabular-nums text-ink-900 dark:text-ink-50">{v}</dd>
            </div>
          ))}
        </dl>
      )}

      <div className="flex flex-wrap items-end gap-3">
        <div className="relative w-56">
          <Search
            className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-400"
            aria-hidden
          />
          <input
            type="search"
            className="input pl-8"
            placeholder={t('fleet.filters.search')}
            aria-label={t('fleet.filters.search')}
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </div>
        <Select
          aria-label={t('fleet.filters.health')}
          className="w-40"
          value={health}
          onChange={setHealth}
          options={[
            { value: '', label: t('fleet.filters.anyHealth') },
            ...HEALTHS.map((h) => ({
              value: h,
              label: `${t(`fleet.health.${h}`)} (${data?.facets.health[h] ?? 0})`,
            })),
          ]}
        />
        <Select
          aria-label={t('fleet.filters.mode')}
          className="w-44"
          value={mode}
          onChange={setMode}
          options={[
            { value: '', label: t('fleet.filters.anyMode') },
            { value: 'in_process', label: t('fleet.mode.in_process') },
            { value: 'dedicated', label: t('fleet.mode.dedicated') },
          ]}
        />
        <span className="flex items-center gap-1.5 text-[13px] text-ink-700 dark:text-ink-200">
          <Checkbox aria-label={t('fleet.filters.alerting')} checked={alerting} onChange={setAlerting} />
          {t('fleet.filters.alerting')}
        </span>
      </div>

      {chosen.length > 0 && canWrite && (
        <div
          role="toolbar"
          aria-label={t('fleet.bulk.label')}
          className="flex flex-wrap items-center gap-2 rounded-lg border border-accent-200 bg-accent-50/60 px-3 py-2 dark:border-accent-900 dark:bg-accent-950/30"
        >
          <span className="text-[13px] font-medium text-ink-800 dark:text-ink-100">
            {t('fleet.bulk.selected', { count: chosen.length })}
          </span>
          <Button icon={Rewind} onClick={() => setBatch('rollback')}>
            {t('fleet.actions.rollback')}
          </Button>
          <Button icon={Scaling} onClick={() => setBatch('scale')}>
            {t('fleet.actions.scale')}
          </Button>
          <Button icon={Pause} onClick={() => setBatch('pause')}>
            {t('fleet.actions.pause')}
          </Button>
          <Button icon={Play} onClick={() => setBatch('resume')}>
            {t('fleet.actions.resume')}
          </Button>
          <HelpTip id="deploy.fleetBatch" />
          <Button variant="ghost" onClick={() => setSelected(new Set())}>
            {t('fleet.bulk.clear')}
          </Button>
        </div>
      )}

      {fleet.isLoading && <p className="hint">{t('states.loading', { ns: 'common' })}</p>}
      {fleet.error && !data && (
        <RetryErrorCard title={t('fleet.loadError')} error={fleet.error} onRetry={() => void fleet.refetch()} />
      )}
      {data && rows.length === 0 && (
        <div className="card text-sm text-ink-500">{data.summary.endpoints === 0 ? t('fleet.empty') : t('fleet.noMatch')}</div>
      )}

      {rows.length > 0 && (
        <div className="overflow-x-auto rounded-xl border border-[#ececef] dark:border-ink-800">
          <table className="w-full min-w-[56rem] text-[13px]">
            <caption className="sr-only">{t('fleet.tableCaption')}</caption>
            <thead className="bg-[#fafafb] dark:bg-ink-900/60">
              <tr>
                <th scope="col" className={`${TH} w-8`}>
                  <Checkbox
                    aria-label={t('fleet.selectAll')}
                    checked={allChecked}
                    onChange={(v) => setSelected(v ? new Set(rows.map((r) => r.id)) : new Set())}
                  />
                </th>
                {COLUMNS.map((c) => {
                  const active = sort === c.key;
                  return (
                    <th
                      key={c.key}
                      scope="col"
                      className={TH}
                      aria-sort={active ? (order === 'asc' ? 'ascending' : 'descending') : 'none'}
                    >
                      <span className="inline-flex items-center gap-1">
                        <button
                          type="button"
                          className="inline-flex items-center gap-0.5 font-medium hover:text-ink-800 dark:hover:text-ink-100"
                          onClick={() => sortBy(c.key)}
                        >
                          {t(`fleet.col.${c.label}`)}
                          {active && (order === 'asc' ? <ArrowUp size={12} aria-hidden /> : <ArrowDown size={12} aria-hidden />)}
                        </button>
                        {c.help && <HelpTip id={c.help} />}
                      </span>
                    </th>
                  );
                })}
                <th scope="col" className={TH}>
                  {t('fleet.col.alerts')}
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <Fragment key={r.id}>
                  <FleetLine
                    row={r}
                    checked={selected.has(r.id)}
                    expanded={open === r.id}
                    onCheck={() => toggle(r.id)}
                    onExpand={() => setOpen(open === r.id ? null : r.id)}
                  />
                  {open === r.id && (
                    <tr>
                      <td colSpan={COLUMNS.length + 2} className="bg-[#fafafb] px-4 py-3 dark:bg-ink-900/40">
                        <FleetRowDetail wsId={wsId} row={r} canWrite={canWrite} />
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {data && data.limits.fleet_actions_per_day != null && (
        <p className="hint">
          {t('fleet.limits', { used: data.limits.fleet_actions_today, max: data.limits.fleet_actions_per_day })}
        </p>
      )}

      <ActionsPanel wsId={wsId} />
      <RunbooksPanel wsId={wsId} canWrite={canWrite} />

      {batch && (
        <BatchActionDialog
          wsId={wsId}
          action={batch}
          rows={chosen}
          onClose={() => setBatch(null)}
          onDone={() => {
            setBatch(null);
            setSelected(new Set());
            void fleet.refetch();
          }}
        />
      )}
    </div>
  );
}

function FleetLine({
  row: r,
  checked,
  expanded,
  onCheck,
  onExpand,
}: {
  row: FleetRow;
  checked: boolean;
  expanded: boolean;
  onCheck: () => void;
  onExpand: () => void;
}) {
  const { t } = useTranslation('deploy');
  const bar = budgetBar(r.budget.remaining_pct);
  const model = r.model?.name ? `${r.model.name}${r.model.version ? ` v${r.model.version}` : ''}` : null;
  return (
    <tr className="border-t border-[#f1f1f3] align-top dark:border-ink-800">
      <td className="px-3 py-2">
        <Checkbox aria-label={t('fleet.selectRow', { slug: r.slug })} checked={checked} onChange={onCheck} />
      </td>
      <td className="px-3 py-2">
        <div className="flex items-start gap-1">
          <button
            type="button"
            aria-expanded={expanded}
            aria-label={t('fleet.details', { slug: r.slug })}
            className="mt-0.5 text-ink-500 hover:text-ink-800"
            onClick={onExpand}
          >
            {expanded ? <ChevronDown size={14} aria-hidden /> : <ChevronRight size={14} aria-hidden />}
          </button>
          <div>
            <Link to={`/deployments/${r.id}`} className="font-medium text-accent-700 hover:underline dark:text-accent-400">
              {r.slug}
            </Link>
            <div className="text-[11.5px] text-ink-500">
              {[model, t(`fleet.mode.${r.mode}`), r.runtime ? runtimeLabel(t, r) : null].filter(Boolean).join(' · ')}
            </div>
          </div>
        </div>
      </td>
      <td className="px-3 py-2">
        <StatusChip tone={healthTone[r.health]}>{t(`fleet.health.${r.health}`)}</StatusChip>
        {r.slo.state === 'breach' && <div className="mt-1 text-[11.5px] text-danger-700">{t('fleet.sloBreach')}</div>}
      </td>
      <td className="px-3 py-2 font-mono tabular-nums">
        {fmtMs(r.latency.p95_ms)}
        {r.slo.p95_target_ms != null && (
          <div className="text-[11.5px] text-ink-500">{t('fleet.target', { value: fmtMs(r.slo.p95_target_ms) })}</div>
        )}
      </td>
      <td className="px-3 py-2">
        {r.budget.state === 'no_slo' ? (
          <span className="text-ink-500">{t('fleet.budget.no_slo')}</span>
        ) : (
          <div className="w-32 space-y-1">
            <div
              role="img"
              aria-label={t('fleet.budget.remaining', { value: bar.label })}
              className="h-1.5 overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800"
            >
              <div
                className={`h-full ${r.budget.state === 'ok' ? 'bg-success-500' : r.budget.state === 'warning' ? 'bg-warn-500' : 'bg-danger-500'}`}
                style={{ width: `${bar.width}%` }}
              />
            </div>
            <StatusChip tone={budgetTone[r.budget.state]}>
              {r.budget.state === 'no_data' ? t('fleet.budget.no_data') : t('fleet.budget.left', { value: bar.label })}
            </StatusChip>
            {r.budget.burn_1h != null && r.budget.burn_1h >= 1 && (
              <div className="text-[11.5px] text-ink-500">{t('fleet.budget.burn', { value: r.budget.burn_1h })}</div>
            )}
          </div>
        )}
      </td>
      <td className="px-3 py-2">
        <StatusChip tone={driftTone[r.drift.state]}>{t(`fleet.drift.${r.drift.state}`)}</StatusChip>
        {r.drift.value != null && <div className="mt-1 font-mono text-[11.5px] text-ink-500">{r.drift.value}</div>}
      </td>
      <td className="px-3 py-2 font-mono tabular-nums">
        {formatInteger(r.traffic.requests_30d)}
        <div className="text-[11.5px] text-ink-500">
          {r.traffic.last_inference_at ? formatDateTime(r.traffic.last_inference_at) : t('fleet.never')}
        </div>
      </td>
      <td className="px-3 py-2 font-mono tabular-nums">{fmtMoney(r.cost.last_30_days, r.cost.currency, r.cost.priced)}</td>
      <td className="px-3 py-2 text-ink-700 dark:text-ink-200">{r.owner?.name ?? '-'}</td>
      <td className="px-3 py-2">
        {r.alerts.open > 0 ? (
          <StatusChip tone="warn">{t('fleet.alertsOpen', { count: r.alerts.open })}</StatusChip>
        ) : (
          <span className="text-ink-400">-</span>
        )}
        {r.runbooks + r.workflows > 0 && (
          <div className="mt-1 text-[11.5px] text-ink-500">
            {t('fleet.runbooksAndWorkflows', { runbooks: r.runbooks, workflows: r.workflows })}
          </div>
        )}
      </td>
    </tr>
  );
}

function runtimeLabel(t: (k: string, o?: Record<string, unknown>) => string, r: FleetRow): string {
  const rt = r.runtime;
  if (!rt) return '';
  if (rt.status === 'scaled_to_zero') return t('fleet.runtimeZero', { name: rt.name });
  return rt.replicas != null
    ? t('fleet.runtimeReplicas', { name: rt.name, count: rt.replicas })
    : t('fleet.runtimeRange', { name: rt.name, min: rt.min_replicas, max: rt.max_replicas });
}

