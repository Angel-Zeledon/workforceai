/**
 * Building blocks of the role home pages: stat tiles, lists, quick actions,
 * "Continue where you left off" and "Needs your attention". Every block
 * reads existing list APIs and degrades to "—" when one is unavailable
 * (a missing permission or feature never breaks Home).
 */
import type { ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  Boxes,
  CheckCircle2,
  Database,
  FolderKanban,
  GitBranch,
  Package,
  Pin,
  PinOff,
  Play,
  Rocket,
  Workflow,
  type LucideIcon,
} from 'lucide-react';
import { deploymentsApi, governanceApi, orchestrationApi, runsApi } from '@/api/endpoints';
import type { ShellEntity } from '@/api/uiState';
import { HelpTip, type HelpId } from '@/components/ui/HelpTip';
import { formatRelativeTime } from '@/i18n/format';
import { usePins, useRecents } from '@/state/uiState';

const FOCUS =
  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 focus-visible:ring-offset-1 dark:focus-visible:ring-offset-ink-900';

/** Shared query options of the home tiles: cached briefly, never retried (a 403 is an answer). */
export const HOME_QUERY = { staleTime: 60_000, retry: false } as const;

export function HomeSection({
  title,
  help,
  action,
  children,
}: {
  title: string;
  help?: HelpId;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="card space-y-3" aria-label={title}>
      <div className="flex items-center justify-between gap-2">
        <h2 className="inline-flex items-center gap-1 text-sm font-semibold text-ink-900 dark:text-ink-50">
          {title}
          {help && <HelpTip id={help} />}
        </h2>
        {action}
      </div>
      {children}
    </section>
  );
}

export interface StatTileProps {
  label: string;
  value: number | undefined;
  loading?: boolean;
  to?: string;
  /** `warn` when the number is a problem (> 0). */
  tone?: 'default' | 'warn';
  icon?: LucideIcon;
}

export function StatTile({ label, value, loading, to, tone = 'default', icon: Icon }: StatTileProps) {
  const { t } = useTranslation('home');
  const warn = tone === 'warn' && (value ?? 0) > 0;
  const body = (
    <>
      <span className="flex items-center gap-1.5 text-xs text-ink-500 dark:text-ink-400">
        {Icon && <Icon size={14} aria-hidden />}
        {label}
      </span>
      <span
        className={`mt-1 block text-2xl font-semibold tabular-nums ${
          warn ? 'text-danger-700 dark:text-danger-400' : 'text-ink-900 dark:text-ink-50'
        }`}
      >
        {loading ? t('tiles.loading') : value === undefined ? t('tiles.unavailable') : value}
      </span>
    </>
  );
  const cls = `block rounded-xl border border-ink-200 bg-white p-3 dark:border-ink-800 dark:bg-ink-900 ${FOCUS}`;
  return to ? (
    <Link to={to} className={`${cls} hover:bg-ink-50 dark:hover:bg-ink-800/60`}>
      {body}
    </Link>
  ) : (
    <div className={cls}>{body}</div>
  );
}

export function TileGrid({ children }: { children: ReactNode }) {
  return <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">{children}</div>;
}

export interface HomeListRow {
  key: string;
  label: string;
  to: string;
  meta?: string;
  icon?: LucideIcon;
  bad?: boolean;
}

export function HomeList({ rows, empty }: { rows: readonly HomeListRow[]; empty: string }) {
  if (rows.length === 0) return <p className="text-sm text-ink-500 dark:text-ink-400">{empty}</p>;
  return (
    <ul className="divide-y divide-ink-100 dark:divide-ink-800">
      {rows.map((r) => {
        const Icon = r.icon;
        return (
          <li key={r.key}>
            <Link
              to={r.to}
              className={`flex items-center gap-2 rounded-md px-1 py-2 text-sm hover:bg-ink-50 dark:hover:bg-ink-800/60 ${FOCUS}`}
            >
              {Icon && <Icon size={15} aria-hidden className="shrink-0 text-ink-400" />}
              <span className="min-w-0 flex-1 truncate font-medium text-ink-800 dark:text-ink-100">{r.label}</span>
              {r.meta && (
                <span className={`shrink-0 text-xs ${r.bad ? 'text-danger-700 dark:text-danger-400' : 'text-ink-500 dark:text-ink-400'}`}>
                  {r.meta}
                </span>
              )}
            </Link>
          </li>
        );
      })}
    </ul>
  );
}

export interface QuickAction {
  key: string;
  label: string;
  to: string;
  icon: LucideIcon;
  /** The page arrives with a later update (placeholder route). */
  soon?: boolean;
}

export function QuickActions({ actions }: { actions: readonly QuickAction[] }) {
  const { t } = useTranslation('home');
  const { t: tn } = useTranslation('nav');
  return (
    <HomeSection title={t('quick.title')} help="workspace.quickActions">
      <ul className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
        {actions.map((a) => (
          <li key={a.key}>
            <Link
              to={a.to}
              className={`flex items-center gap-2 rounded-lg border border-ink-200 px-3 py-2 text-sm font-medium text-ink-700 hover:bg-ink-50 dark:border-ink-800 dark:text-ink-200 dark:hover:bg-ink-800/60 ${FOCUS}`}
            >
              <a.icon size={15} aria-hidden className="shrink-0 text-accent-600 dark:text-accent-400" />
              <span className="min-w-0 flex-1 truncate">{a.label}</span>
              {a.soon && (
                <span className="shrink-0 rounded bg-ink-100 px-1.5 text-[10.5px] font-semibold uppercase tracking-wide text-ink-500 dark:bg-ink-800 dark:text-ink-400">
                  {tn('soonBadge')}
                </span>
              )}
            </Link>
          </li>
        ))}
      </ul>
    </HomeSection>
  );
}

const KIND_ICONS: Record<string, LucideIcon> = {
  dataset: Database,
  model: Package,
  endpoint: Rocket,
  run: Play,
  project: FolderKanban,
  experiment: Boxes,
  recipe: Workflow,
};

/** "Continue where you left off" (recents of this workspace) plus pins. */
export function ContinueCard({ wsId }: { wsId: string }) {
  const { t } = useTranslation('home');
  const recents = useRecents().filter((r) => !r.ws_id || r.ws_id === wsId);
  const [pins, setPins] = usePins();
  const wsPins = pins.filter((p) => !p.ws_id || p.ws_id === wsId);
  const pinned = new Set(pins.map((p) => p.path));
  const togglePin = (item: ShellEntity) =>
    setPins(pinned.has(item.path) ? pins.filter((p) => p.path !== item.path) : [{ ...item, at: undefined }, ...pins]);

  const row = (item: ShellEntity) => {
    const Icon = KIND_ICONS[item.kind] ?? Boxes;
    const isPinned = pinned.has(item.path);
    const PinIcon = isPinned ? PinOff : Pin;
    const kind = t(`kinds.${item.kind}` as 'kinds.dataset', { defaultValue: item.kind });
    return (
      <li key={item.path} className="flex items-center gap-1">
        <Link
          to={item.path}
          className={`flex min-w-0 flex-1 items-center gap-2 rounded-md px-1 py-2 text-sm hover:bg-ink-50 dark:hover:bg-ink-800/60 ${FOCUS}`}
        >
          <Icon size={15} aria-hidden className="shrink-0 text-ink-400" />
          <span className="min-w-0 flex-1 truncate font-medium text-ink-800 dark:text-ink-100">{item.label}</span>
          <span className="shrink-0 text-xs text-ink-500 dark:text-ink-400">
            {kind}
            {item.at ? ` · ${formatRelativeTime(item.at)}` : ''}
          </span>
        </Link>
        <button
          type="button"
          onClick={() => togglePin(item)}
          aria-label={isPinned ? t('continue.unpin', { name: item.label }) : t('continue.pin', { name: item.label })}
          title={isPinned ? t('continue.unpin', { name: item.label }) : t('continue.pin', { name: item.label })}
          aria-pressed={isPinned}
          className={`h-8 w-8 shrink-0 rounded-md text-ink-400 hover:bg-ink-100 hover:text-ink-700 dark:hover:bg-ink-800 dark:hover:text-ink-100 inline-flex items-center justify-center ${FOCUS}`}
        >
          <PinIcon size={14} aria-hidden />
        </button>
      </li>
    );
  };

  return (
    <HomeSection title={t('continue.title')} help="workspace.recents">
      {wsPins.length > 0 && (
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-500 dark:text-ink-400">{t('continue.pinned')}</h3>
          <ul className="divide-y divide-ink-100 dark:divide-ink-800">{wsPins.map(row)}</ul>
        </div>
      )}
      {recents.length === 0 ? (
        <p className="text-sm text-ink-500 dark:text-ink-400">{t('continue.empty')}</p>
      ) : (
        <ul className="divide-y divide-ink-100 dark:divide-ink-800">{recents.filter((r) => !pinned.has(r.path)).map(row)}</ul>
      )}
    </HomeSection>
  );
}

/** Pending approvals, failed runs, failing workflows and paused endpoints of the workspace. */
export function AttentionCard({ wsId }: { wsId: string }) {
  const { t } = useTranslation('home');
  const approvals = useQuery({
    queryKey: ['approvals', wsId, 'pending'],
    queryFn: () => governanceApi.list(wsId, 'pending'),
    ...HOME_QUERY,
  });
  const failedRuns = useQuery({
    queryKey: ['home', wsId, 'runs', 'failed'],
    queryFn: () => runsApi.listForWorkspace(wsId, { status: 'failed', limit: 20 }),
    ...HOME_QUERY,
  });
  const workflows = useQuery({
    queryKey: ['home', wsId, 'workflows'],
    queryFn: () => orchestrationApi.list(wsId, { limit: 100 }),
    ...HOME_QUERY,
  });
  const endpoints = useQuery({
    queryKey: ['deployments', wsId],
    queryFn: () => deploymentsApi.list(wsId),
    ...HOME_QUERY,
  });
  const failingWorkflows = (workflows.data?.items ?? []).filter((w) => w.last_run_status === 'failed').length;
  const paused = (endpoints.data ?? []).filter((d) => d.status === 'paused' || d.status === 'pending_approval').length;
  const items = [
    { key: 'approvals', count: approvals.data?.length ?? 0, to: `/workspaces/${wsId}/models?tab=approvals`, icon: CheckCircle2 },
    { key: 'failedRuns', count: failedRuns.data?.total ?? failedRuns.data?.items.length ?? 0, to: `/workspaces/${wsId}/runs?status=failed`, icon: Play },
    { key: 'failedWorkflows', count: failingWorkflows, to: `/workspaces/${wsId}/orchestration`, icon: GitBranch },
    { key: 'pausedEndpoints', count: paused, to: `/workspaces/${wsId}/deployments`, icon: Rocket },
  ].filter((i) => i.count > 0);
  return (
    <HomeSection title={t('attention.title')} help="workspace.attention">
      {items.length === 0 ? (
        <p className="text-sm text-ink-500 dark:text-ink-400">{t('attention.empty')}</p>
      ) : (
        <ul className="space-y-1">
          {items.map((i) => (
            <li key={i.key}>
              <Link
                to={i.to}
                className={`flex items-center gap-2 rounded-md px-1 py-1.5 text-sm text-ink-800 hover:bg-ink-50 dark:text-ink-100 dark:hover:bg-ink-800/60 ${FOCUS}`}
              >
                <AlertTriangle size={15} aria-hidden className="shrink-0 text-warn-600 dark:text-warn-400" />
                <i.icon size={15} aria-hidden className="shrink-0 text-ink-400" />
                {t(`attention.${i.key}` as 'attention.approvals', { count: i.count })}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </HomeSection>
  );
}
