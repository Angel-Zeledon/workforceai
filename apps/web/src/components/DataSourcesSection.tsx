/**
 * Workspace-scoped data-sources section. Replaces the legacy
 * "DataSourcesCard" sidebar widget — now a full-width section with
 * a single "Add data" CTA (upload a file or connect a database), plus a
 * clean list of existing data sources.
 */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { BarChart3, Blend, Database, History, Images, Plus, Sparkles, Trash2, TriangleAlert } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { dataSourcesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Dialog } from './Dialog';
import { Button } from './ui/Button';
import { buttonClass } from './ui/buttonStyles';
import { WithHelp } from '@/components/ui/HelpTip';

import { Card } from './ui/Card';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { AddDataDialog } from './AddDataDialog';
import type { AddDataTab } from './AddDataDialog';
import { SourceOriginBadge } from './AddDataImport';
import { useKindLabel } from './connectionForm.helpers';
import { catalogApi } from '@/api/catalog';
import { CertBadge } from '@/components/catalog/common';
import { contractsApi } from '@/api/transforms';
import { FreshnessPill } from '@/components/transforms/FreshnessPill';
import { AnalyzeDatasetModal } from './AnalyzeDatasetModal';
import { DatasetExploreModal } from './DatasetExploreModal';
import { EmptyState } from '@/components/ui/EmptyState';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { formatBytes, formatInteger } from '@/i18n/format';
import { isImageDataSource } from '@/api/imageEndpoints';
import type { DataSource } from '@/api/types';
import { useProjectQuery } from '@/nav/useProjectQuery';
import { EmptyNext } from '@/components/onboarding/EmptyNext';

export interface DataSourcesSectionProps {
  workspaceId: string;
}

const ROW_ACTION =
  'inline-flex items-center gap-1.5 rounded-lg px-2 py-1 text-xs font-medium text-ink-600 transition-colors hover:bg-ink-100 disabled:opacity-50 dark:text-ink-300 dark:hover:bg-ink-800';

export function DataSourcesSection({ workspaceId }: DataSourcesSectionProps) {
  // Inside a project: its datasets keep the project (and its flow bar).
  const projectQuery = useProjectQuery();
  const projectId = new URLSearchParams(useLocation().search).get('project') ?? undefined;
  const nav = useNavigate();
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
  const [addTab, setAddTab] = useState<AddDataTab>('file');
  const openAdd = (tab: AddDataTab = 'file') => {
    setAddTab(tab);
    setAddOpen(true);
  };
  const [addedName, setAddedName] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<{ id: string; name: string } | null>(null);
  // Freshness badge per dataset (age against the limit of its data contract).
  const freshness = useQuery({
    queryKey: ['freshness', workspaceId],
    queryFn: () => contractsApi.freshness(workspaceId),
    retry: false,
  });
  const freshById = new Map((freshness.data ?? []).map((f) => [f.data_source_id, f]));
  // Certified / deprecated badge per dataset (trusted-data catalog).
  const certs = useQuery({
    queryKey: ['catalog', workspaceId, 'badges'],
    queryFn: () => catalogApi.list(workspaceId, { limit: 200 }),
    retry: false,
  });
  const certById = new Map((certs.data?.items ?? []).map((i) => [i.id, i.certification]));
  const usage = useQuery({
    queryKey: ['data-sources', workspaceId, deleting?.id, 'usage'],
    queryFn: () => dataSourcesApi.usage((deleting as { id: string }).id),
    enabled: deleting !== null,
    gcTime: 0,
  });
  const closeDelete = () => {
    remove.reset();
    setDeleting(null);
  };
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
          <h2 className="h-section">
            <WithHelp id="data.dataSource">{t('sources.title')}</WithHelp>
          </h2>
          <p className="mt-0.5 text-sm text-ink-500">
            {t('sources.subtitle')}
          </p>
        </div>
        <div className="flex items-center gap-2">
          {canWrite && (
            <Button
              icon={Sparkles}
              onClick={() => openAdd('samples')}
              title={t('sources.browseSamplesHint')}
            >
              {t('sources.browseSamples')}
            </Button>
          )}
          {canWrite && csvs.length > 0 && (
            <Link
              to={`/workspaces/${workspaceId}/prepare${projectId ? `?project=${projectId}` : ''}`}
              title={t('sources.prepareHint')}
              className={buttonClass('secondary')}
            >
              <Blend className="h-4 w-4 shrink-0" aria-hidden />
              {t('sources.prepare')}
            </Link>
          )}
          {canWrite && csvs.length > 0 && (
            <Button variant="primary" icon={Plus} onClick={() => openAdd()}>
              {t('sources.addData')}
            </Button>
          )}
        </div>
      </header>

      {addedName && (
        <div
          role="status"
          className="rounded-md bg-success-50 px-3 py-2 text-sm text-success-700 dark:bg-success-500/15 dark:text-success-300"
        >
          {t('sources.addedBanner', { name: addedName })}
        </div>
      )}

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
          description={
            <>
              {t('sources.emptyBody')}
              {canWrite && (
                <>
                  {' '}
                  <button
                    type="button"
                    className="font-medium text-accent-600 hover:underline dark:text-accent-400"
                    onClick={() => openAdd('samples')}
                  >
                    {t('sources.emptyTrySample')}
                  </button>
                </>
              )}
            </>
          }
          nextStep={{ label: t('sources.emptyNextStep'), to: `/workspaces/${workspaceId}` }}
          extra={<EmptyNext wsId={workspaceId} />}
          action={
            canWrite ? { label: t('sources.addData'), onClick: () => openAdd() } : undefined
          }
        />
      )}

      {csvs.length > 0 && (
        <>
        <ul className="divide-y divide-[#f1f1f3] rounded-xl border border-[#ececef] bg-white dark:divide-ink-800 dark:border-ink-800 dark:bg-ink-900">
          {paginate(csvs, page).map((d) => {
            if (isImageDataSource(d)) {
              return (
                <ImageSourceRow
                  key={d.id}
                  source={d}
                  workspaceId={workspaceId}
                  canWrite={canWrite}
                  deleting={remove.isPending}
                  onDelete={() => setDeleting({ id: d.id, name: d.name })}
                />
              );
            }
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
                      <SourceOriginBadge config={d.config} />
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
                  {freshById.has(d.id) && freshById.get(d.id)?.status !== 'unknown' ? <FreshnessPill value={freshById.get(d.id)} /> : null}
                  {certById.get(d.id) && certById.get(d.id) !== 'none' ? <CertBadge value={certById.get(d.id)!} /> : null}
                  <Link
                    to={`/workspaces/${workspaceId}/datasets/${d.id}/profile${projectQuery}`}
                    className={ROW_ACTION}
                    title={t('sources.exploreHint')}
                  >
                    <BarChart3 className="h-3.5 w-3.5" aria-hidden />
                    {t('sources.explore')}
                  </Link>
                  <Link
                    to={`/workspaces/${workspaceId}/datasets/${d.id}${projectQuery}`}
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
        onAdded={setAddedName}
        initialTab={addTab}
        projectId={projectId}
        onPipelineCreated={(specId) =>
          nav(`/workspaces/${workspaceId}/projects/${projectId}/pipeline-studio/${specId}`)
        }
      />

      <Dialog
        open={deleting !== null}
        onClose={closeDelete}
        title={t('sources.deleteTitle')}
        description={deleting ? t('sources.deleteBody', { name: deleting.name }) : undefined}
        size="sm"
      >
        {usage.data &&
          (usage.data.experiments > 0 || usage.data.analyses > 0 || usage.data.schedules > 0) && (
            <div
              role="alert"
              className="mb-3 flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200"
            >
              <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
              <div>
                <p className="font-medium">{t('sources.inUseTitle')}</p>
                <ul className="mt-1 list-disc pl-4">
                  {usage.data.experiments > 0 && (
                    <li>
                      {t('sources.inUseExperiments', { count: usage.data.experiments })}
                    </li>
                  )}
                  {usage.data.analyses > 0 && (
                    <li>{t('sources.inUseAnalyses', { count: usage.data.analyses })}</li>
                  )}
                  {usage.data.schedules > 0 && (
                    <li>{t('sources.inUseSchedules', { count: usage.data.schedules })}</li>
                  )}
                </ul>
                <p className="mt-1">{t('sources.inUseConsequence')}</p>
              </div>
            </div>
          )}
        {usage.isError && (
          <p className="mb-3 text-sm text-ink-500">{t('sources.usageUnknown')}</p>
        )}
        {remove.error && <p className="error mb-3">{errorMessage(remove.error)}</p>}
        <div className="flex items-center justify-end gap-2">
          <Button variant="ghost" onClick={closeDelete}>
            {t('actions.cancel', { ns: 'common' })}
          </Button>
          <Button
            variant="secondary"
            className="!border-red-600 !bg-red-600 !text-white hover:!border-red-700 hover:!bg-red-700"
            disabled={remove.isPending}
            onClick={() => {
              if (deleting) {
                remove.mutate(deleting.id, { onSuccess: closeDelete });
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

    </section>
  );
}

/** A set of photos in the list: opens its own page, with an Images badge. */
function ImageSourceRow({
  source: d,
  workspaceId,
  canWrite,
  deleting,
  onDelete,
}: {
  source: DataSource;
  workspaceId: string;
  canWrite: boolean;
  deleting: boolean;
  onDelete: () => void;
}) {
  const { t } = useTranslation('data');
  const { t: ti } = useTranslation('images');
  const cfg = d.config as { n_images?: number; size_bytes?: number; classes?: Record<string, number> };
  const nClasses = cfg.classes ? Object.keys(cfg.classes).length : null;
  return (
    <li className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 px-3.5 py-3">
      <Link
        to={`/workspaces/${workspaceId}/image-sources/${d.id}`}
        className="-mx-2 flex min-w-0 flex-1 items-center gap-3 rounded-lg px-2 py-1 text-left transition-colors hover:bg-ink-50 dark:hover:bg-ink-800"
      >
        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-accent-50 text-accent-600 dark:bg-accent-500/15 dark:text-accent-400">
          <Images className="h-4 w-4" aria-hidden />
        </span>
        <div className="min-w-0">
          <p className="truncate text-sm font-medium text-ink-900 dark:text-ink-50">
            {d.name} <span className="pill-accent ml-1 align-middle">{ti('kind.images')}</span>
          </p>
          <p className="mt-0.5 text-xs text-ink-500">
            {cfg.n_images != null && <>{ti('page.images', { count: cfg.n_images, n: formatInteger(cfg.n_images) })}</>}
            {nClasses != null && <> · {ti('page.classes', { count: nClasses, n: formatInteger(nClasses) })}</>}
            {cfg.size_bytes != null && <> · {formatBytes(cfg.size_bytes)}</>}
          </p>
        </div>
      </Link>
      {canWrite && (
        <button
          type="button"
          className={`${ROW_ACTION} hover:!text-red-600`}
          onClick={onDelete}
          disabled={deleting}
          title={t('actions.delete', { ns: 'common' })}
          aria-label={t('sources.deleteAria', { name: d.name })}
        >
          <Trash2 className="h-3.5 w-3.5" aria-hidden />
        </button>
      )}
    </li>
  );
}
