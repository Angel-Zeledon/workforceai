/**
 * /admin/audit — installation-wide audit log viewer, superuser only.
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
import { ChevronRight } from 'lucide-react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { Trans, useTranslation } from 'react-i18next';
import { auditApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { useAuthStore } from '@/state/auth';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import type { AuditLogRead } from '@/api/types';
import { EMPTY_VALUE, formatDateTime } from '@/i18n/format';
import { CodeBox } from '@/components/ui/CodeBox';

export function AuditLogViewer() {
  const me = useAuthStore((s) => s.user);
  const { t } = useTranslation('admin');
  const [action, setAction] = useState('');
  const [targetType, setTargetType] = useState('');
  const [limit, setLimit] = useState(100);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [rawPage, setPage] = useState(0);
  useEffect(() => setPage(0), [action, targetType, limit]);

  const filters = useMemo(
    () => ({
      action: action.trim() || undefined,
      target_type: targetType.trim() || undefined,
      limit,
    }),
    [action, targetType, limit],
  );

  const rows = useQuery({
    queryKey: ['audit-logs', filters],
    queryFn: () => auditApi.listAdmin(filters),
    enabled: !!me?.is_superuser,
  });
  const page = clampPage(rawPage, rows.data?.length ?? 0, 25);

  if (me && !me.is_superuser) {
    return (
      <div className="space-y-4">
        <h1 className="text-xl font-semibold">{t('auditLog.title')}</h1>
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
      <header>
        <nav className="text-xs text-ink-500 mb-2">
          <Link to="/" className="hover:text-ink-900 dark:hover:text-ink-50">
            {t('auditLog.breadcrumbHome')}
          </Link>
          <span className="mx-1">/</span>
          <span>{t('auditLog.breadcrumbAdmin')}</span>
          <span className="mx-1">/</span>
          <span>{t('auditLog.title')}</span>
        </nav>
        <h1 className="text-xl font-semibold">{t('auditLog.title')}</h1>
        <p className="mt-1 text-sm text-ink-500">{t('auditLog.intro')}</p>
      </header>

      <section className="card">
        <form
          className="grid gap-3 md:grid-cols-[1fr_1fr_10rem_auto]"
          onSubmit={(e) => {
            e.preventDefault();
            rows.refetch();
          }}
        >
          <div>
            <label className="field" htmlFor="f-action">
              {t('auditLog.filterAction')}
            </label>
            <input
              id="f-action"
              className="input"
              placeholder={t('auditLog.filterActionPlaceholder')}
              value={action}
              onChange={(e) => setAction(e.target.value)}
            />
          </div>
          <div>
            <label className="field" htmlFor="f-target">
              {t('auditLog.filterTargetType')}
            </label>
            <input
              id="f-target"
              className="input"
              placeholder={t('auditLog.filterTargetTypePlaceholder')}
              value={targetType}
              onChange={(e) => setTargetType(e.target.value)}
            />
          </div>
          <div>
            <label className="field" htmlFor="f-limit">
              {t('auditLog.filterLimit')}
            </label>
            <input
              id="f-limit"
              className="input"
              type="number"
              min={1}
              max={500}
              value={limit}
              onChange={(e) => setLimit(Number(e.target.value) || 100)}
            />
          </div>
          <div className="flex items-end">
            <button type="submit" className="btn-secondary">
              {t('actions.apply', { ns: 'common' })}
            </button>
          </div>
        </form>
      </section>

      {rows.isLoading && <p className="hint">{t('states.loading', { ns: 'common' })}</p>}
      {rows.error && <p className="error">{errorMessage(rows.error)}</p>}

      {rows.data && (
        <section className="card p-0 overflow-hidden">
          <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-white text-ink-500 dark:bg-ink-900">
              <tr>
                <th className="px-4 py-2 text-left font-medium">{t('auditLog.colWhen')}</th>
                <th className="px-4 py-2 text-left font-medium">{t('auditLog.colAction')}</th>
                <th className="px-4 py-2 text-left font-medium">{t('auditLog.colMethod')}</th>
                <th className="px-4 py-2 text-left font-medium">{t('auditLog.colPath')}</th>
                <th className="px-4 py-2 text-left font-medium">{t('auditLog.colStatus')}</th>
                <th className="px-4 py-2 text-left font-medium">{t('auditLog.colUser')}</th>
              </tr>
            </thead>
            <tbody>
              {rows.data.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center hint">
                    {t('auditLog.empty')}
                  </td>
                </tr>
              )}
              {paginate(rows.data, page, 25).map((row) => (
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
          <Pagination
            page={page}
            total={rows.data.length}
            pageSize={25}
            onPage={setPage}
            className="border-t border-ink-200 px-4 py-2 dark:border-ink-800"
          />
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
        <td className="px-4 py-2 font-mono text-xs text-ink-500 truncate max-w-xs">
          {row.user_id ?? EMPTY_VALUE}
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
