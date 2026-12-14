/** History tab: stored runs of the workspace, filter by tool, open, rename, delete. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { History as HistoryIcon, Pencil, Trash2 } from 'lucide-react';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { scienceApi, type ScienceCatalog, type ScienceRun, type ScienceRunItem } from '@/api/science';
import { Button } from '@/components/ui/Button';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip } from '@/components/ui/HelpTip';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { Select } from '@/components/ui/Select';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { fmtNum, langOf, loc } from './localized';
import { INPUT } from './styles';

const PAGE = 25;

export function HistoryTab({
  wsId,
  catalog,
  canWrite,
  onOpen,
}: {
  wsId: string;
  catalog: ScienceCatalog;
  canWrite: boolean;
  onOpen: (run: ScienceRun) => void;
}) {
  const { t, i18n } = useTranslation('science');
  const lang = langOf(i18n.language);
  const qc = useQueryClient();
  const [tool, setTool] = useState('');
  const [page, setPage] = useState(0);
  const [renaming, setRenaming] = useState<{ id: string; name: string } | null>(null);
  const [confirm, setConfirm] = useState<string | null>(null);
  const list = useQuery({
    queryKey: ['science-runs', wsId, tool, page],
    queryFn: () => scienceApi.runs(wsId, { tool: tool || undefined, limit: PAGE, offset: page * PAGE }),
  });
  const refresh = () => void qc.invalidateQueries({ queryKey: ['science-runs', wsId] });
  const open = useMutation({ mutationFn: (id: string) => scienceApi.getRun(wsId, id), onSuccess: onOpen });
  const rename = useMutation({
    mutationFn: (r: { id: string; name: string }) => scienceApi.renameRun(wsId, r.id, r.name),
    onSuccess: () => {
      setRenaming(null);
      refresh();
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => scienceApi.removeRun(wsId, id),
    onSuccess: () => {
      setConfirm(null);
      refresh();
    },
  });
  const toolTitle = (id: string) => loc(catalog.tools.find((x) => x.id === id)?.title, lang) || id;
  const total = list.data?.total ?? 0;
  const failure = open.error ?? rename.error ?? remove.error;

  const row = (r: ScienceRunItem) => {
    const metrics = Object.entries(r.metrics ?? {}).slice(0, 3);
    return (
      <li key={r.id} className="flex flex-wrap items-center gap-3 py-2.5" data-testid="history-row">
        <div className="min-w-0 flex-1">
          {renaming?.id === r.id ? (
            <form
              className="flex items-center gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                if (renaming.name.trim()) rename.mutate({ id: r.id, name: renaming.name.trim() });
              }}
            >
              <input autoFocus aria-label={t('history.rename')} className={INPUT} value={renaming.name} onChange={(e) => setRenaming({ id: r.id, name: e.target.value })} />
              <Button type="submit" variant="primary" disabled={rename.isPending}>
                {t('history.save')}
              </Button>
              <Button onClick={() => setRenaming(null)}>{t('history.cancel')}</Button>
            </form>
          ) : (
            <>
              <p className="truncate text-sm font-semibold">{r.name || toolTitle(r.tool)}</p>
              <p className="truncate text-xs text-ink-500 dark:text-ink-400">
                {toolTitle(r.tool)} · {formatDateTime(r.created_at)}
                {r.created_by ? ` · ${r.created_by.name}` : ''} · {t('history.ms', { ms: formatInteger(r.duration_ms) })}
                {r.tracking_run_id ? ` · ${t('history.tracked')}` : ''}
              </p>
              {metrics.length ? (
                <p className="truncate font-mono text-[11px] text-ink-500 dark:text-ink-400">{metrics.map(([k, v]) => `${k}=${fmtNum(v)}`).join('  ')}</p>
              ) : null}
            </>
          )}
        </div>
        {renaming?.id === r.id ? null : (
          <div className="flex items-center gap-1">
            <Button disabled={open.isPending} onClick={() => open.mutate(r.id)}>
              {t('history.open')}
            </Button>
            {canWrite ? (
              <>
                <Button variant="ghost" icon={Pencil} aria-label={t('history.renameAria', { name: r.name || toolTitle(r.tool) })} onClick={() => setRenaming({ id: r.id, name: r.name ?? '' })} />
                {confirm === r.id ? (
                  <>
                    <Button className="text-danger-600 dark:text-danger-400" disabled={remove.isPending} onClick={() => remove.mutate(r.id)}>
                      {t('history.confirmDelete')}
                    </Button>
                    <Button onClick={() => setConfirm(null)}>{t('history.cancel')}</Button>
                  </>
                ) : (
                  <Button variant="ghost" icon={Trash2} aria-label={t('history.deleteAria', { name: r.name || toolTitle(r.tool) })} onClick={() => setConfirm(r.id)} />
                )}
              </>
            ) : null}
          </div>
        )}
      </li>
    );
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <div className="min-w-[16rem]">
          <div className="mb-1 flex items-center gap-1">
            <label className="text-[13px] font-semibold" htmlFor="sci-hist-tool">
              {t('history.filter')}
            </label>
            <HelpTip id="science.history" />
          </div>
          <Select
            id="sci-hist-tool"
            value={tool}
            onChange={(v) => {
              setTool(v);
              setPage(0);
            }}
            options={[{ value: '', label: t('history.allTools') }, ...catalog.tools.map((x) => ({ value: x.id, label: loc(x.title, lang) }))]}
          />
        </div>
        {catalog.tools.length === 0 ? null : <p className="pb-2 text-xs text-ink-500 dark:text-ink-400">{t('history.total', { total: formatInteger(total) })}</p>}
      </div>
      {failure ? (
        <p role="alert" className="text-sm text-danger-600 dark:text-danger-400">
          {errorMessage(failure)}
        </p>
      ) : null}
      {list.isError ? (
        <RetryErrorCard error={list.error} onRetry={() => void list.refetch()} />
      ) : list.isLoading ? (
        <p className="text-sm text-ink-500 dark:text-ink-400" role="status">
          {t('loading')}
        </p>
      ) : total === 0 ? (
        <EmptyState icon={HistoryIcon} title={t('history.emptyTitle')} description={t('history.emptyBody')} />
      ) : (
        <>
          <ul className="card divide-y divide-ink-100 dark:divide-ink-800">{list.data!.items.map(row)}</ul>
          {total > PAGE ? (
            <div className="flex items-center gap-2">
              <Button disabled={page === 0} onClick={() => setPage(page - 1)}>
                {t('history.prev')}
              </Button>
              <Button disabled={(page + 1) * PAGE >= total} onClick={() => setPage(page + 1)}>
                {t('history.next')}
              </Button>
            </div>
          ) : null}
        </>
      )}
    </div>
  );
}
