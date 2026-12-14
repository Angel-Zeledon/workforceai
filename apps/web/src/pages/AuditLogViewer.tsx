/**
 * Platform admin > Audit tab (`/admin/users?tab=audit`) — installation-wide audit
 * log viewer, superuser only. The old `/admin/audit` URL
 * redirects to the tab (see App.tsx).
 *
 * A simple table with action / method / path / status / user / workspace
 * columns plus a filter bar (action + target_type + limit). The
 * disclosure button in each row's first cell (or a click anywhere on the
 * row) opens its scrubbed payload inline.
 *
 * Workspace-admin-scoped view lives at
 * /workspaces/:wsId/audit and reuses the same table, filtered server-side.
 */

import { useEffect, useId, useMemo, useState } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Trans, useTranslation } from 'react-i18next';
import { auditApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { useAuthStore } from '@/state/auth';
import type { AuditLogRead } from '@/api/types';
import { EMPTY_VALUE, formatDateTime, formatInteger } from '@/i18n/format';
import { CodeBox } from '@/components/ui/CodeBox';
import { HelpLabel } from '@/components/workspace/HelpLabel';
import { WithHelp } from '@/components/ui/HelpTip';

const PAGE_SIZE = 25;
const FILTER_DEBOUNCE_MS = 300;

/** `value`, but only after it has stopped changing for `ms`. */
function useDebounced<T>(value: T, ms: number): T {
  const [out, setOut] = useState(value);
  useEffect(() => {
    const id = window.setTimeout(() => setOut(value), ms);
    return () => window.clearTimeout(id);
  }, [value, ms]);
  return out;
}

/** Installation-wide log (superuser) or, with `workspaceId`, that workspace's log (admin). */
export function AuditLogPanel({ workspaceId }: { workspaceId?: string } = {}) {
  const me = useAuthStore((s) => s.user);
  const { t } = useTranslation('admin');
  const [action, setAction] = useState('');
  const [targetType, setTargetType] = useState('');
  const [expanded, setExpanded] = useState<string | null>(null);
  const [page, setPage] = useState(0);
  // Typing filters the list after a pause; Enter applies immediately.
  const [applied, setApplied] = useState({ action: '', targetType: '' });
  const typed = useMemo(() => ({ action, targetType }), [action, targetType]);
  const settled = useDebounced(typed, FILTER_DEBOUNCE_MS);
  useEffect(() => {
    setApplied((prev) =>
      prev.action === settled.action && prev.targetType === settled.targetType ? prev : settled,
    );
    setPage(0);
  }, [settled]);
  const timeZone = useMemo(() => Intl.DateTimeFormat().resolvedOptions().timeZone, []);

  // One extra row tells us whether a next page exists (the API returns a bare list).
  const filters = useMemo(
    () => ({
      action: applied.action.trim() || undefined,
      target_type: applied.targetType.trim() || undefined,
      limit: PAGE_SIZE + 1,
      offset: page * PAGE_SIZE,
    }),
    [applied, page],
  );

  const rows = useQuery({
    queryKey: ['audit-logs', workspaceId ?? 'all', filters],
    queryFn: () =>
      workspaceId ? auditApi.listForWorkspace(workspaceId, filters) : auditApi.listAdmin(filters),
    // The workspace log is gated server-side (workspace admin or superuser).
    enabled: workspaceId ? true : !!me?.is_superuser,
    placeholderData: keepPreviousData,
  });
  const hasNext = (rows.data?.length ?? 0) > PAGE_SIZE;
  const visible = (rows.data ?? []).slice(0, PAGE_SIZE);

  if (!workspaceId && me && !me.is_superuser) {
    return (
      <div className="space-y-4">
        <p className="error">
          <Trans
            t={t}
            i18nKey="auditLog.forbidden"
            components={{ code: <code className="font-mono text-xs" /> }}
          />
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <p className="hint">{t('auditLog.intro')}</p>

      <section className="card">
        <form
          className="grid gap-3 md:grid-cols-2"
          onSubmit={(e) => {
            e.preventDefault();
            setApplied({ action, targetType });
            setPage(0);
          }}
        >
          <div>
            <HelpLabel htmlFor="f-action" help="workspace.auditAction">
              {t('auditLog.filterAction')}
            </HelpLabel>
            <input
              id="f-action"
              className="input"
              placeholder={t('auditLog.filterActionPlaceholder')}
              value={action}
              onChange={(e) => setAction(e.target.value)}
            />
          </div>
          <div>
            <HelpLabel htmlFor="f-target" help="workspace.auditTargetType">
              {t('auditLog.filterTargetType')}
            </HelpLabel>
            <input
              id="f-target"
              className="input"
              placeholder={t('auditLog.filterTargetTypePlaceholder')}
              value={targetType}
              onChange={(e) => setTargetType(e.target.value)}
            />
          </div>
        </form>
        <p className="hint mt-3">{t('auditLog.timezone', { tz: timeZone })}</p>
      </section>

      {rows.isLoading && <p className="hint">{t('states.loading', { ns: 'common' })}</p>}
      {rows.error && <p className="error">{errorMessage(rows.error)}</p>}

      {rows.data && (
        <section className="card p-0 overflow-hidden">
          <div className="overflow-x-auto table-scroll">
          <table className="w-full text-sm">
            <thead className="bg-white text-ink-500 dark:bg-ink-900">
              <tr>
                <th className="px-4 py-2 text-left font-medium">{t('auditLog.colWhen')}</th>
                <th className="px-4 py-2 text-left font-medium">{t('auditLog.colAction')}</th>
                <th className="px-4 py-2 text-left font-medium">{t('auditLog.colMethod')}</th>
                <th className="px-4 py-2 text-left font-medium">{t('auditLog.colPath')}</th>
                <th className="px-4 py-2 text-left font-medium"><WithHelp id="workspace.auditStatus">{t('auditLog.colStatus')}</WithHelp></th>
                <th className="px-4 py-2 text-left font-medium">{t('auditLog.colUser')}</th>
              </tr>
            </thead>
            <tbody>
              {visible.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center hint">
                    {t('auditLog.empty')}
                  </td>
                </tr>
              )}
              {visible.map((row) => (
                <RowCells
                  key={row.id}
                  row={row}
                  expanded={expanded === row.id}
                  onToggle={() =>
                    setExpanded((prev) => (prev === row.id ? null : row.id))
                  }
                />
              ))}
            </tbody>
          </table>
          </div>
          {(page > 0 || hasNext) && (
            <nav
              aria-label={t('pagination.label', { ns: 'common' })}
              className="flex items-center justify-between gap-3 border-t border-ink-200 px-4 py-2 text-xs text-ink-500 dark:border-ink-800"
            >
              <span>{t('auditLog.pageLabel', { page: formatInteger(page + 1) })}</span>
              <span className="flex items-center gap-1.5">
                <button
                  type="button"
                  className="btn-secondary h-7 w-7 !p-0"
                  aria-label={t('pagination.previous', { ns: 'common' })}
                  disabled={page <= 0}
                  onClick={() => setPage((p) => Math.max(0, p - 1))}
                >
                  <ChevronLeft size={14} aria-hidden />
                </button>
                <button
                  type="button"
                  className="btn-secondary h-7 w-7 !p-0"
                  aria-label={t('pagination.next', { ns: 'common' })}
                  disabled={!hasNext}
                  onClick={() => setPage((p) => p + 1)}
                >
                  <ChevronRight size={14} aria-hidden />
                </button>
              </span>
            </nav>
          )}
        </section>
      )}
    </div>
  );
}

function RowCells({
  row,
  expanded,
  onToggle,
}: {
  row: AuditLogRead;
  expanded: boolean;
  onToggle: () => void;
}) {
  const { t } = useTranslation('admin');
  const detailsId = useId();
  const when = formatDateTime(row.created_at);
  const tone =
    row.status_code && row.status_code >= 500
      ? 'text-danger-700 dark:text-danger-400'
      : row.status_code && row.status_code >= 400
        ? 'text-warn-700 dark:text-warn-400'
        : 'text-ink-600 dark:text-ink-400';
  return (
    <>
      <tr
        className="border-t border-ink-200 hover:bg-ink-50 cursor-pointer dark:border-ink-800 dark:hover:bg-ink-800/40"
        onClick={onToggle}
      >
        <td className="px-4 py-2 text-xs text-ink-500 dark:text-ink-400 font-mono whitespace-nowrap">
          {/* The row click is a mouse shortcut; this button is the keyboard
              and screen-reader control. */}
          <button
            type="button"
            aria-expanded={expanded}
            aria-controls={expanded ? detailsId : undefined}
            aria-label={t('auditLog.detailsAria', { action: row.action, when })}
            onClick={(e) => {
              e.stopPropagation();
              onToggle();
            }}
            className="inline-flex items-center gap-1 rounded text-left hover:text-ink-900 dark:hover:text-ink-50"
          >
            <ChevronRight
              size={14}
              aria-hidden
              className={`shrink-0 transition-transform ${expanded ? 'rotate-90' : ''}`}
            />
            {when}
          </button>
        </td>
        <td className="px-4 py-2 font-mono text-xs text-ink-900 dark:text-ink-50">{row.action}</td>
        <td className="px-4 py-2 font-mono text-xs text-ink-500">
          {row.method}
        </td>
        <td
          className="px-4 py-2 font-mono text-xs text-ink-500 truncate max-w-md"
          title={row.path}
        >
          {row.path}
        </td>
        <td className={`px-4 py-2 font-mono text-xs ${tone}`}>
          {row.status_code ?? EMPTY_VALUE}
        </td>
        <td
          className="px-4 py-2 font-mono text-xs text-ink-500 truncate max-w-xs"
          title={row.user_id ?? undefined}
        >
          {row.user_email ?? row.user_id ?? EMPTY_VALUE}
        </td>
      </tr>
      {expanded && (
        <tr id={detailsId} className="border-t border-ink-200 bg-white/80 dark:border-ink-800 dark:bg-ink-900/60">
          <td colSpan={6} className="px-4 py-3">
            <div className="grid gap-3 md:grid-cols-2">
              <div>
                <p className="text-xs uppercase tracking-wider text-ink-500 mb-1">
                  {t('auditLog.payload')}
                </p>
                {row.payload ? (
                  <CodeBox raw compact>
                    {JSON.stringify(row.payload, null, 2)}
                  </CodeBox>
                ) : (
                  <CodeBox compact>{t('auditLog.payloadNone')}</CodeBox>
                )}
              </div>
              {/* API field names and raw values: not translated. */}
              <div data-i18n-ignore className="space-y-1 text-xs text-ink-500 font-mono">
                <p>
                  workspace_id: <span className="text-ink-900 dark:text-ink-50">{row.workspace_id ?? EMPTY_VALUE}</span>
                </p>
                <p>
                  target_type:{' '}
                  <span className="text-ink-900 dark:text-ink-50">{row.target_type ?? EMPTY_VALUE}</span>
                </p>
                <p>
                  target_id: <span className="text-ink-900 dark:text-ink-50">{row.target_id ?? EMPTY_VALUE}</span>
                </p>
                <p>
                  ip_address: <span className="text-ink-900 dark:text-ink-50">{row.ip_address ?? EMPTY_VALUE}</span>
                </p>
                <p
                  className="truncate"
                  title={row.user_agent ?? undefined}
                >
                  user_agent: <span className="text-ink-900 dark:text-ink-50">{row.user_agent ?? EMPTY_VALUE}</span>
                </p>
              </div>
            </div>
          </td>
        </tr>
      )}
    </>
  );
}
