/**
 * Workspace-scoped data-sources section. Replaces the legacy
 * "DataSourcesCard" sidebar widget — now a full-width section with
 * a single "Add data" CTA (upload a file or connect a database), plus a
 * clean list of existing data sources.
 */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { BarChart3, Database, History, Plus, Sparkles, Trash2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { dataSourcesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Dialog } from './Dialog';
import { Button } from './ui/Button';
import { Card } from './ui/Card';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { AddDataDialog } from './AddDataDialog';
import { useKindLabel } from './connectionForm.helpers';
import { AnalyzeDatasetModal } from './AnalyzeDatasetModal';
import { DatasetExploreModal } from './DatasetExploreModal';
import { SampleDatasetsBrowserModal } from './SampleDatasetsBrowserModal';
import { EmptyState } from '@/components/ui/EmptyState';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { formatBytes, formatInteger } from '@/i18n/format';

export interface DataSourcesSectionProps {
  workspaceId: string;
}

const ROW_ACTION =
  'inline-flex items-center gap-1.5 rounded-lg px-2 py-1 text-xs font-medium text-ink-600 transition-colors hover:bg-ink-100 disabled:opacity-50 dark:text-ink-300 dark:hover:bg-ink-800';

export function DataSourcesSection({ workspaceId }: DataSourcesSectionProps) {
  const qc = useQueryClient();
  const { t } = useTranslation('data');
  const kindLabel = useKindLabel();
  // Adding, registering samples and deleting are writes; read-only roles browse.
  const { canWrite } = useWorkspaceAccess(workspaceId);

  const list = useQuery({
    queryKey: ['data-sources', workspaceId],
    queryFn: () => dataSourcesApi.list(workspaceId),
    enabled: !!workspaceId,
  });

  const remove = useMutation({
    mutationFn: (id: string) => dataSourcesApi.remove(id),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ['data-sources', workspaceId] }),
  });

  const [addOpen, setAddOpen] = useState(false);
  const [deleting, setDeleting] = useState<{ id: string; name: string } | null>(null);
  const [sampleBrowserOpen, setSampleBrowserOpen] = useState(false);
  const [analyzing, setAnalyzing] = useState<{ id: string; name: string } | null>(
    null,
  );
  const [exploring, setExploring] = useState<{ id: string; name: string } | null>(
    null,
  );

  const csvs = list.data ?? [];
  const [pageRaw, setPage] = useState(0);
  const page = clampPage(pageRaw, csvs.length);

  return (
    <section>
      <header className="mb-3 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="h-section">{t('sources.title')}</h2>
          <p className="mt-0.5 text-sm text-ink-500">
            {t('sources.subtitle')}
          </p>
        </div>
        <div className="flex items-center gap-2">
          {canWrite && (
            <Button
              icon={Sparkles}
              onClick={() => setSampleBrowserOpen(true)}
              title={t('sources.browseSamplesHint')}
            >
              {t('sources.browseSamples')}
            </Button>
          )}
          {canWrite && csvs.length > 0 && (
            <Button variant="primary" icon={Plus} onClick={() => setAddOpen(true)}>
              {t('sources.addData')}
            </Button>
          )}
        </div>
      </header>

      {list.isLoading && (
        <Card>
          <p className="text-sm text-ink-500">{t('sources.loading')}</p>
        </Card>
      )}
      {list.error && (
        <Card>
          <p className="text-sm text-red-600 dark:text-red-400">{errorMessage(list.error)}</p>
        </Card>
      )}

      {list.data && csvs.length === 0 && (
        <EmptyState
          icon={Database}
          title={t('sources.emptyTitle')}
          description={t('sources.emptyBody')}
          nextStep={{ label: t('sources.emptyNextStep'), to: `/workspaces/${workspaceId}` }}
          action={
            canWrite ? { label: t('sources.addData'), onClick: () => setAddOpen(true) } : undefined
          }
        />
      )}

      {csvs.length > 0 && (
        <>
        <ul className="divide-y divide-[#f1f1f3] rounded-xl border border-[#ececef] bg-white dark:divide-ink-800 dark:border-ink-800 dark:bg-ink-900">
          {paginate(csvs, page).map((d) => {
            const cfg = d.config as {
              rows?: number;
              size_bytes?: number;
              columns?: string[];
            };
            return (
              <li
                key={d.id}
                className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 px-3.5 py-3"
              >
                <button
                  type="button"
                  className="min-w-0 flex items-center gap-3 text-left flex-1 rounded-lg -mx-2 px-2 py-1 hover:bg-ink-50 dark:hover:bg-ink-800 transition-colors"
                  onClick={() => setExploring({ id: d.id, name: d.name })}
                  title={t('sources.exploreModalHint')}
                >
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-accent-50 text-accent-600 dark:bg-accent-500/15 dark:text-accent-400">
                    <Database className="h-4 w-4" aria-hidden />
                  </span>
                  <div className="min-w-0">
                    <p className="text-sm font-medium text-ink-900 dark:text-ink-50 truncate">
                      {d.name}
                    </p>
                    <p className="text-xs text-ink-500 mt-0.5">
                      {cfg.rows != null && (
                        <>{t('sources.rows', { count: cfg.rows, n: formatInteger(cfg.rows) })} · </>
                      )}
                      {cfg.size_bytes != null ? formatBytes(cfg.size_bytes) : kindLabel(d.kind)}
                      {cfg.columns?.length != null && (
                        <>
                          {' · '}
                          {t('sources.columns', {
                            count: cfg.columns.length,
                            n: formatInteger(cfg.columns.length),
                          })}
                        </>
                      )}
                    </p>
                  </div>
                </button>
                <div className="flex shrink-0 items-center gap-1">
                  <Link
                    to={`/workspaces/${workspaceId}/datasets/${d.id}/profile`}
                    className={ROW_ACTION}
                    title={t('sources.exploreHint')}
                  >
                    <BarChart3 className="h-3.5 w-3.5" aria-hidden />
                    {t('sources.explore')}
                  </Link>
                  <Link
                    to={`/workspaces/${workspaceId}/datasets/${d.id}`}
                    className={ROW_ACTION}
                    title={t('sources.versionsHint')}
                  >
                    <History className="h-3.5 w-3.5" aria-hidden />
                    {t('sources.versions')}
                  </Link>
                  <button
                    type="button"
                    className={ROW_ACTION}
                    onClick={() => setAnalyzing({ id: d.id, name: d.name })}
                    title={t('sources.analyzeHint')}
                  >
                    <Sparkles className="h-3.5 w-3.5" aria-hidden />
                    {t('sources.analyze')}
                  </button>
                  {canWrite && (
                    <button
                      type="button"
                      className={`${ROW_ACTION} hover:!text-red-600`}
                      onClick={() => setDeleting({ id: d.id, name: d.name })}
                      disabled={remove.isPending}
                      title={t('actions.delete', { ns: 'common' })}
                      aria-label={t('sources.deleteAria', { name: d.name })}
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden />
                    </button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
        <Pagination page={page} total={csvs.length} onPage={setPage} className="mt-3" />
        </>
      )}

      <AddDataDialog
        workspaceId={workspaceId}
        open={addOpen}
        onClose={() => setAddOpen(false)}
      />

      <Dialog
        open={deleting !== null}
        onClose={() => setDeleting(null)}
        title={t('sources.deleteTitle')}
        description={deleting ? t('sources.deleteBody', { name: deleting.name }) : undefined}
        size="sm"
      >
        {remove.error && <p className="error mb-3">{errorMessage(remove.error)}</p>}
        <div className="flex items-center justify-end gap-2">
          <Button variant="ghost" onClick={() => setDeleting(null)}>
            {t('actions.cancel', { ns: 'common' })}
          </Button>
          <Button
            variant="primary"
            disabled={remove.isPending}
            onClick={() => {
              if (deleting) {
                remove.mutate(deleting.id, { onSuccess: () => setDeleting(null) });
              }
            }}
          >
            {remove.isPending ? t('sources.deleting') : t('actions.delete', { ns: 'common' })}
          </Button>
        </div>
      </Dialog>

      {analyzing && (
        <AnalyzeDatasetModal
          workspaceId={workspaceId}
          dataSourceId={analyzing.id}
          dataSourceName={analyzing.name}
          open
          onClose={() => setAnalyzing(null)}
        />
      )}

      {exploring && (
        <DatasetExploreModal
          dataSourceId={exploring.id}
          dataSourceName={exploring.name}
          open
          onClose={() => setExploring(null)}
        />
      )}

      <SampleDatasetsBrowserModal
        workspaceId={workspaceId}
        open={sampleBrowserOpen}
        onClose={() => setSampleBrowserOpen(false)}
      />
    </section>
  );
}
